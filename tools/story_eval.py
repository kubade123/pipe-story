"""Live story evaluation (VPS only, never CI): every simulated scenario x track
through the real pipeline and narrator, with a hard cost guard. A track is a story
language and a storyteller: `en:roast`, `id:roast`, `id:mbak-senja` (a custom soul
from tools/eval_souls/). Indonesian tracks are checked for language (detected from the
text) and, live, judged for natural Indonesian by one extra call per track.

    tools/story-eval [--scenarios a,b] [--tracks en:roast,id:mbak-senja] [--voices roast,coach,noir]
                     [--max-calls 400] [--max-usd 0.25] [--no-judge]
                     [--modes data,portfolio,learner,balance | none] [--mode-tracks en:roast]
                     [--provider anthropic|fake] [--model claude-haiku-5-5] [--effort medium]
                     [--prompts-ref GIT_REF] [--compare OLD/summary.json] [--out selftest-report]

Writes <out>/YYYYMMDD-HHMM/report.html (self-contained) and summary.json.

The API key is read from ANTHROPIC_API_KEY, or else from --key-file (default
~/.config/pipestory/anthropic.env, KEY=value lines) into this process only. It is
never printed or written anywhere; the run ends with a scan of everything it wrote.
"""

from __future__ import annotations

import argparse
import difflib
import html
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))

from pipestory import db  # noqa: E402
from pipestory.config import Config, Paths  # noqa: E402
from pipestory.narrator import engine  # noqa: E402
from pipestory.narrator import providers as prov  # noqa: E402
from pipestory.run import run as run_day  # noqa: E402
from pipestory.simulate import SCENARIOS, SIM_TOML, check_day, chrome_dir, find_secrets, simulate  # noqa: E402

VOICES = ("roast", "coach", "noir")
DEFAULT_TRACKS = "en:roast,en:coach,en:noir,id:roast,id:coach,id:noir,id:mbak-senja"
EVAL_SOULS = ROOT / "tools" / "eval_souls"
# function words for a simple language check of an episode's prose
LANG_WORDS = {
    "en": {"the", "and", "of", "to", "you", "your", "was", "is", "with", "that", "at", "it", "this", "for", "in", "on", "had", "were", "but", "then"},
    "id": {"yang", "dan", "di", "ke", "dari", "ini", "itu", "kamu", "nggak", "tidak", "sudah", "untuk", "dengan", "karena", "tapi", "juga",
           "ada", "akan", "lagi", "saja", "aja", "banget", "pukul", "sampai", "jadi", "masih", "kita", "hari", "lalu", "sih", "kok", "udah"},
}
# $ per token, prompts up to 100K tokens. Thinking tokens are billed (and reported) as output.
PRICES = {
    "claude-haiku-5-5": (0.10e-6, 0.50e-6),
    "claude-sonnet-5-5": (2.0e-6, 10.0e-6),
    "claude-opus-5-5": (4.0e-6, 20.0e-6),
    "fake-1": (0.0, 0.0),
}
DEFAULT_KEY_FILE = Path.home() / ".config" / "pipestory" / "anthropic.env"
STOP = {"the", "a", "an", "of", "and", "in", "on", "to", "at", "for", "with", "is", "it", "that", "this", "by", "from", "your", "you"}


class GuardStop(prov.ProviderError):
    pass


@dataclass
class CostGuard:
    """Refuses a call that could push the total over the budget. The worst case of
    a call is its estimated input plus the full max_tokens of output, so the
    total stays under --max-usd whatever the model answers."""

    max_calls: int
    max_usd: float
    price_in: float
    price_out: float
    calls: int = 0
    spent: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    stopped: str = ""
    log: list = field(default_factory=list)

    def worst_case(self, est_in_tokens: int, max_tokens: int) -> float:
        return est_in_tokens * self.price_in + max_tokens * self.price_out

    def before(self, est_in_tokens: int, max_tokens: int) -> None:
        if self.stopped:
            raise GuardStop(self.stopped)
        if self.calls + 1 > self.max_calls:
            self.stopped = f"cost guard: --max-calls {self.max_calls} reached"
        elif self.spent + self.worst_case(est_in_tokens, max_tokens) > self.max_usd:
            self.stopped = (
                f"cost guard: next call could cost up to ${self.worst_case(est_in_tokens, max_tokens):.4f}; "
                f"${self.spent:.4f} spent of --max-usd {self.max_usd}"
            )
        if self.stopped:
            raise GuardStop(self.stopped)

    def after(self, usage: dict | None) -> float:
        self.calls += 1
        u = usage or {}
        tin = u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
        tout = u.get("output_tokens", 0)
        cost = tin * self.price_in + tout * self.price_out
        self.spent += cost
        self.tokens_in += tin
        self.tokens_out += tout
        self.log.append({"input_tokens": tin, "output_tokens": tout, "usd": round(cost, 6)})
        return cost


def install_guard(guard: CostGuard, counter: dict) -> None:
    """Wrap every provider's complete() with the guard (anthropic and fake alike)."""
    for cls in (prov.AnthropicProvider, prov.FakeProvider):
        orig = cls.complete
        if getattr(orig, "_guarded", False):
            orig = orig._orig

        def guarded(self, messages, schema, _orig=orig):
            body = self.request_body(messages, schema)
            est_in = len(json.dumps(body, ensure_ascii=False)) // 3 + 50  # chars/3 overestimates tokens for this JSON-heavy text
            guard.before(est_in, int(body.get("max_tokens", 16000)) if isinstance(body, dict) else 16000)
            self.last_usage = None
            try:
                return _orig(self, messages, schema)
            finally:
                # a call that reached the API is counted even when it failed afterwards
                if self.last_usage is not None or self.name == "fake":
                    counter["calls"].append(dict(self.last_usage or {"input_tokens": 0, "output_tokens": 0}))
                    guard.after(self.last_usage)

        guarded._guarded = True
        guarded._orig = orig
        cls.complete = guarded


def load_key(key_file: Path) -> None:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return
    try:
        text = key_file.read_text(encoding="utf-8")
    except OSError:
        raise SystemExit(f"no ANTHROPIC_API_KEY in the environment and {key_file} cannot be read")
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[7:]
        if line.startswith("ANTHROPIC_API_KEY="):
            os.environ["ANTHROPIC_API_KEY"] = line.split("=", 1)[1].strip().strip("'\"")
            return
    raise SystemExit(f"{key_file} has no ANTHROPIC_API_KEY= line")


def live_preflight(key_file: Path) -> None:
    """A live evaluation that cannot call the API must fail, not quietly turn every
    episode into a template: the package and the key are checked before anything runs."""
    try:
        import anthropic  # noqa: F401, PLC0415
    except ImportError:
        raise SystemExit('LIVE EVALUATION NOT POSSIBLE: the anthropic package is not installed (pip install "./pipeline[anthropic]")')
    try:
        load_key(key_file)
    except SystemExit as e:
        raise SystemExit(f"LIVE EVALUATION NOT POSSIBLE: {e}")


def live_calls(summary: dict) -> int:
    """API calls that returned an answer (attempts that only errored do not count)."""
    return sum(int(r.get("calls") or 0) for r in summary.get("runs", []))


def prompts_from_ref(ref: str) -> Path:
    """The narrator prompts as they were at a git ref (for a before/after comparison)."""
    d = Path(tempfile.mkdtemp(prefix="pipestory-prompts-"))
    rel = "pipeline/pipestory/narrator/prompts"
    names = subprocess.run(["git", "-C", str(ROOT), "ls-tree", "--name-only", f"{ref}:{rel}"], capture_output=True, text=True, check=True).stdout.split()
    for n in names:
        blob = subprocess.run(["git", "-C", str(ROOT), "show", f"{ref}:{rel}/{n}"], capture_output=True, text=True, check=True).stdout
        (d / n).write_text(blob, encoding="utf-8")
    return d


def llm_toml(provider: str, model: str, effort: str, lang: str = "en") -> str:
    if provider == "fake":
        llm = '[llm]\nprovider = "fake"\nfake_mode = "echo"\n'
    else:
        llm = f'[llm]\nprovider = "anthropic"\nmodel = "{model}"\neffort = "{effort}"\nallow_cloud = true\napi_key_env = "ANTHROPIC_API_KEY"\n'
    head, _, tail = SIM_TOML.partition("[llm]")
    if lang == "id":  # an Indonesian owner writes their profile in Indonesian
        head = head.replace('weekly_goal = "ship the partition fix"', 'weekly_goal = "beresin perbaikan partisi"').replace(
            'inside_jokes = ["nothing named FINAL is ever final"]', 'inside_jokes = ["file bernama FINAL nggak pernah final"]').replace(
            'avoid_topics = ["salary"]', 'avoid_topics = ["gaji"]')
    return head + llm + "\n[notify]" + tail.split("[notify]", 1)[1] + f'\n[language]\napp = "en"\nstories = "{lang}"\n'


def parse_tracks(spec: str) -> list[tuple[str, str]]:
    out = []
    for t in [x.strip() for x in spec.split(",") if x.strip()]:
        lang, _, voice = t.partition(":") if ":" in t else ("en", ":", t)
        if lang not in ("en", "id"):
            raise SystemExit(f"unknown language in track {t}")
        if voice not in VOICES and not (EVAL_SOULS / f"{voice}.md").exists():
            raise SystemExit(f"track {t}: {voice} is neither a built-in voice nor tools/eval_souls/{voice}.md")
        out.append((lang, voice))
    return out


def episode_text(doc: dict | None) -> str:
    if not doc:
        return ""
    parts = [doc.get("title", ""), doc.get("dek", ""), doc.get("hook", ""), doc.get("previously_on", "")]
    for a in doc.get("acts") or []:
        parts += [a.get("heading", ""), *(a.get("paragraphs") or [])]
    nt = doc.get("next_time") or {}
    parts += [nt.get("heading", ""), nt.get("body", ""), nt.get("prediction", ""), *(doc.get("learned") or [])]
    return " ".join(p for p in parts if p)


def detect_language(text: str) -> dict:
    """{'lang': 'id'|'en'|None, 'id': share, 'en': share} from function words."""
    toks = re.findall(r"[a-z]+", (text or "").lower())
    if not toks:
        return {"lang": None, "id": 0.0, "en": 0.0}
    sh = {k: sum(1 for t in toks if t in ws) / len(toks) for k, ws in LANG_WORDS.items()}
    return {"lang": max(sh, key=sh.get) if max(sh.values()) > 0 else None, **{k: round(v, 3) for k, v in sh.items()}}


# --------------------------------------------------------------- metrics ---


def words(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", (t or "").lower()) if w not in STOP}


def title_similarity(titles: list[str]) -> dict:
    """Mean pairwise similarity of the titles of one day across voices: word
    Jaccard (content words) and character ratio; 1.0 = identical."""
    pairs = list(itertools.combinations([t for t in titles if t], 2))
    if not pairs:
        return {"jaccard": None, "char": None, "identical_pairs": 0, "pairs": 0}
    jac = []
    for a, b in pairs:
        wa, wb = words(a), words(b)
        jac.append(len(wa & wb) / len(wa | wb) if wa | wb else 1.0)
    ch = [difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() for a, b in pairs]
    return {
        "jaccard": round(sum(jac) / len(jac), 3),
        "char": round(sum(ch) / len(ch), 3),
        "identical_pairs": sum(1 for a, b in pairs if a.strip().lower() == b.strip().lower()),
        "pairs": len(pairs),
    }


def content_words(t: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9']+", (t or "").lower()) if w not in STOP]


def is_repeat(a: str, b: str) -> bool:
    """Two titles of one voice on different days that say the same thing: half of
    their content words shared, or a shared two-word phrase ("scenic route")."""
    wa, wb = set(content_words(a)), set(content_words(b))
    if wa | wb and len(wa & wb) / len(wa | wb) >= 0.5:
        return True
    pa, pb = content_words(a), content_words(b)
    return bool({tuple(pa[i:i + 2]) for i in range(len(pa) - 1)} & {tuple(pb[i:i + 2]) for i in range(len(pb) - 1)})


def title_repeats(runs: list[dict]) -> dict:
    """Per track (or voice), pairs of titles across the simulated days that repeat each other."""
    out = {}
    for v in dict.fromkeys(r["voice"] for r in runs):
        ts = [(r["scenario"], r["title"]) for r in runs if r["voice"] == v and r.get("title") and r.get("status") in ("passed", "retried")]
        out[v] = [[a, b] for (_, a), (_, b) in itertools.combinations(ts, 2) if is_repeat(a, b)]
    return {"pairs": sum(len(x) for x in out.values()), "per_voice": out}


def mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 3) if xs else None


# ------------------------------------------------------------------- run ---


def evaluate(args) -> tuple[dict, Path]:
    scenarios = [s for s in (args.scenarios.split(",") if args.scenarios else SCENARIOS)]
    tracks = parse_tracks(args.tracks if args.tracks else ",".join(f"en:{v}" for v in args.voices.split(",")) if args.voices else DEFAULT_TRACKS)
    voices = [f"{lang}:{v}" for lang, v in tracks]  # track ids
    for s in scenarios:
        if s not in SCENARIOS:
            raise SystemExit(f"unknown scenario {s}")
    model = "fake-1" if args.provider == "fake" else args.model
    pin, pout = PRICES.get(model, PRICES["claude-opus-5-5"])
    guard = CostGuard(args.max_calls, args.max_usd, pin, pout)
    counter = {"calls": []}
    install_guard(guard, counter)
    if args.prompts_ref:
        engine.PROMPTS = prompts_from_ref(args.prompts_ref)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    out = Path(args.out).resolve() / (stamp + (f"-{args.label}" if args.label else ""))
    out.mkdir(parents=True, exist_ok=True)
    homes = out / "homes"
    d = date.fromisoformat(args.date)
    runs, days = [], {}
    quiet = lambda *a, **k: None  # noqa: E731
    # One home per voice; the scenarios are consecutive days in it, so each episode
    # sees that voice's earlier episodes (previous_episodes: titles, next-time) as in real use.
    from datetime import timedelta  # noqa: PLC0415

    for (lang, voice), v in zip(tracks, voices):
        home = homes / v.replace(":", "-")
        if lang == "id" and getattr(args, "style_file", ""):
            (home / "style").mkdir(parents=True, exist_ok=True)
            (home / "style" / "id.md").write_text(Path(args.style_file).expanduser().read_text(encoding="utf-8"), encoding="utf-8")
        if voice not in VOICES:
            (home / "souls").mkdir(parents=True, exist_ok=True)
            (home / "souls" / f"{voice}.md").write_text((EVAL_SOULS / f"{voice}.md").read_text(encoding="utf-8"), encoding="utf-8")
        for i, sc in enumerate(scenarios):
            di = d + timedelta(days=i)
            m = simulate(home, sc, di, args.seed)
            os.environ["PIPESTORY_HOME"] = str(home)
            os.environ["PIPESTORY_CHROME_USER_DATA"] = str(chrome_dir(home))
            rc = run_day(home, di, force=True, log=quiet, chrome_dir=chrome_dir(home), episode=False)
            con = db.connect(Paths(home).db)
            try:
                probs = check_day(con, m)
            finally:
                con.close()
            prev = days.get(sc, {"build_exit": 0, "beat_problems": [], "secrets": {}})
            days[sc] = {"build_exit": max(rc, prev["build_exit"]), "beat_problems": sorted(set(prev["beat_problems"]) | set(probs)),
                        "secrets": m.get("secrets", {}) or prev["secrets"], "date": str(di), "labels": m.get("labels")}
            if i == 0:
                (home / "pipestory.toml").write_text(llm_toml(args.provider, model, args.effort, lang), encoding="utf-8")
                s = prov.LLMSettings.from_config(Config.load(home).llm)
                if s.is_cloud:
                    engine.record_approval(Paths(home), s, Path("tools/story-eval (simulated data only)"))
            r = {"scenario": sc, "voice": v, "language": lang, "storyteller": voice, "date": str(di), "status": "skipped", "title": "", "dek": "", "hook": "", "violations": [],
                 "fallback_reason": None, "calls": 0, "input_tokens": 0, "output_tokens": 0, "usd": 0.0, "doc": None}
            if guard.stopped:
                r["fallback_reason"] = guard.stopped
                runs.append(r)
                continue
            # M4: promises in the previous day's notes, to see whether the episode calls them back
            prev_promises = []
            for f in sorted((home / "media" / str(di - timedelta(days=1))).glob("*.insights.json")):
                prev_promises += json.loads(f.read_text(encoding="utf-8")).get("promises", [])
            n0 = len(counter["calls"])
            try:
                res = engine.build_episode(home, di, voice=voice, force=True, toast=False, log=quiet)
                doc = res.doc
            except engine.EpisodeError as e:
                r.update(status="error", fallback_reason=str(e))
                runs.append(r)
                continue
            calls = counter["calls"][n0:]
            tin = sum(c.get("input_tokens", 0) + c.get("cache_read_input_tokens", 0) + c.get("cache_creation_input_tokens", 0) for c in calls)
            tout = sum(c.get("output_tokens", 0) for c in calls)
            stopped_here = bool(guard.stopped) and (doc.get("fallback_reason") or "").find("cost guard") >= 0
            r.update(
                status="guard-stopped" if stopped_here else doc["validation_status"],
                title=doc.get("title", ""),
                dek=doc.get("dek", ""),
                hook=doc.get("hook", ""),
                violations=doc.get("validation_notes", []),
                fallback_reason=doc.get("fallback_reason"),
                calls=len(calls),
                input_tokens=tin,
                output_tokens=tout,
                usd=round(tin * pin + tout * pout, 6),
                doc=doc,
                stop_reasons=[c.get("stop_reason") for c in calls],
                # M3: generated snapshot cards (one per beat that has something to show)
                cards=[p.get("kind") for p in doc.get("photos", [])],
                notes_today=len(doc.get("commentary", [])),
                promise_callback=None if not prev_promises else bool(
                    {w for p in prev_promises for w in words(p) if len(w) >= 5}
                    & words(" ".join([doc.get("previously_on", ""), doc.get("hook", ""), (doc.get("next_time") or {}).get("heading", ""), (doc.get("next_time") or {}).get("body", "")]))
                ),
                cards_missing=[b["beat_id"] for b in doc.get("beats", []) if b["beat_id"] not in {p.get("beat_id") for p in doc.get("photos", [])}],
                doc_language=doc.get("language"),
                detected=detect_language(episode_text(doc)),
                soul=doc.get("soul"),
            )
            runs.append(r)
            print(f"  {sc:<20} {v:<16} {r['status']:<13} {r['calls']} call(s) ${r['usd']:.4f} cards={','.join(r['cards']) or '-'}  {r['title']}", flush=True)
    order = {sc: i for i, sc in enumerate(scenarios)}
    runs.sort(key=lambda r: (order[r["scenario"]], voices.index(r["voice"])))
    mode_runs = evaluate_modes(args, homes, scenarios, voices, d, days, guard, counter, pin, pout, quiet)
    # M6: the recap of the simulated week, written per voice home (one storyteller call each)
    recaps = {}
    from pipestory import lookback  # noqa: PLC0415

    for v in voices:
        home = homes / v.replace(":", "-")
        if not (home / "episodes").exists():
            continue
        os.environ["PIPESTORY_HOME"] = str(home)
        y, w, _ = d.isocalendar()
        notes = []
        try:
            rc = lookback.summary(home, "month", d.strftime("%Y-%m"), force=True, log=notes.append) if not guard.stopped else None
        except Exception as e:  # noqa: BLE001
            rc, notes = None, [f"{type(e).__name__}: {e}"]
        if rc:
            recaps[v] = {"title": rc["title"], "arc": rc["arc"], "writer": rc["writer"], "episodes": rc["episode_count"], "notes": notes}
    summary = summarize(args, model, runs, days, guard, homes, scenarios, voices)
    summary["recaps"] = recaps
    summary["judge"] = judge_tracks(args, model, runs, guard, homes) if args.provider == "anthropic" and args.judge else {}
    summary["modes"] = summarize_modes(mode_runs, days)
    if args.compare:
        try:
            summary["compare"] = compare(json.loads(Path(args.compare).read_text(encoding="utf-8")), summary)
        except (OSError, ValueError) as e:
            summary["compare"] = {"error": f"cannot read {args.compare}: {e}"}
    (out / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "report.html").write_text(render_html(summary, runs), encoding="utf-8")
    key_scan(out)
    return summary, out


def evaluate_modes(args, homes, scenarios, voices, d, days, guard, counter, pin, pout, quiet) -> list[dict]:
    """M7: every mode of every simulated day, per voice home (the days already built)."""
    from datetime import timedelta  # noqa: PLC0415

    from pipestory import modes  # noqa: PLC0415

    want = [m for m in (args.modes.split(",") if args.modes not in ("", "none") else []) if m]
    mvoices = [v for v in (args.mode_tracks.split(",") if args.mode_tracks else voices) if v in voices]
    out = []
    for v in mvoices:  # a track id, "en:roast" (the home's [language] stories decides the language)
        home = homes / v.replace(":", "-")
        os.environ["PIPESTORY_HOME"] = str(home)
        for i, sc in enumerate(scenarios):
            di = d + timedelta(days=i)
            for m in want:
                r = {"scenario": sc, "voice": v, "mode": m, "date": str(di), "status": "skipped", "calls": 0, "usd": 0.0, "violations": [],
                     "fallback_reason": None, "words": None}
                if guard.stopped:
                    r["fallback_reason"] = guard.stopped
                    out.append(r)
                    continue
                n0 = len(counter["calls"])
                try:
                    doc = modes.build_mode(home, di, m, voice=v.split(":", 1)[-1], force=True, log=quiet)
                except modes.ModeError as e:
                    r.update(status="error", fallback_reason=str(e))
                    out.append(r)
                    continue
                calls = counter["calls"][n0:]
                tin = sum(c.get("input_tokens", 0) + c.get("cache_read_input_tokens", 0) + c.get("cache_creation_input_tokens", 0) for c in calls)
                tout = sum(c.get("output_tokens", 0) for c in calls)
                fr = doc.get("fallback_reason") or ""
                st = doc["validation_status"]
                if "cost guard" in fr:
                    st = "guard-stopped"
                elif st == "template" and fr.startswith("nothing for the storyteller"):
                    st = "no-words"
                words = {"data": lambda x: x.get("commentary"),
                         "portfolio": lambda x: [(e["title"], e["summary"]) for e in x.get("entries", [])],
                         "learner": lambda x: [(t.get("til"), t.get("question")) for t in x.get("topics", [])],
                         "balance": lambda x: [x.get("reflection")] + [s["text"] for s in x.get("suggestions", [])]}[m](doc)
                r.update(status=st, calls=len(calls), input_tokens=tin, output_tokens=tout, usd=round(tin * pin + tout * pout, 6),
                         violations=doc.get("validation_notes", []), fallback_reason=doc.get("fallback_reason"), words=words,
                         prompt_version=doc.get("prompt_version"))
                labels = (days.get(sc) or {}).get("labels")
                if labels and m == "portfolio":
                    from pipestory.modes import evaluate as mev  # noqa: PLC0415

                    r["portfolio_score"] = mev.portfolio(doc.get("entries", []), labels)
                if labels and m == "learner":
                    from pipestory.modes import evaluate as mev  # noqa: PLC0415

                    r["learner_score"] = mev.learner(doc.get("topics", []), labels)
                out.append(r)
                print(f"  mode {m:<9} {sc:<20} {v:<6} {st:<13} {r['calls']} call(s) ${r['usd']:.4f}", flush=True)
    return out


def summarize_modes(mode_runs: list[dict], days: dict) -> dict:
    per = {}
    for m in sorted({r["mode"] for r in mode_runs}):
        rs = [r for r in mode_runs if r["mode"] == m]
        done = [r for r in rs if r["status"] in ("passed", "retried", "template")]
        c = {k: sum(1 for r in done if r["status"] == k) for k in ("passed", "retried", "template")}
        per[m] = {"runs": len(done), **c, "no_words": sum(1 for r in rs if r["status"] == "no-words"),
                  "pass_rate": round((c["passed"] + c["retried"]) / len(done), 3) if done else None,
                  "first_try_rate": round(c["passed"] / len(done), 3) if done else None,
                  "calls": sum(r["calls"] for r in rs), "usd": round(sum(r["usd"] for r in rs), 6),
                  "prompt_version": next((r.get("prompt_version") for r in rs if r.get("prompt_version")), None)}
    pf = [r["portfolio_score"] for r in mode_runs if r.get("portfolio_score")]
    ln = [r["learner_score"] for r in mode_runs if r.get("learner_score")]
    return {"per_mode": per, "portfolio_eval": pf[:1][0] if pf else None, "learner_eval": ln[:1][0] if ln else None,
            "templates": [{k: r[k] for k in ("mode", "scenario", "voice", "fallback_reason", "violations")} for r in mode_runs if r["status"] == "template"],
            "runs": mode_runs}


def privacy_scan(homes: Path, days: dict) -> dict:
    """Every seeded secret against every prompt payload, LLM answer and output file."""
    secrets = {}
    for sc, info in days.items():
        secrets.update(info.get("secrets") or {})
    texts, files = {}, 0
    for p in homes.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(homes)
        if len(rel.parts) > 1 and (rel.parts[1] in ("logs", "episodes", "stories", "reports", "learner", "portfolio") or rel.parts[1] == "portfolio.json"):
            texts[str(rel)] = p.read_text(encoding="utf-8", errors="replace")
            files += 1
    prompt_files = sum(1 for k in texts if "/prompts/" in k.replace("\\", "/"))
    hits = find_secrets(texts, secrets) if secrets else []
    return {"secrets_seeded": len(secrets), "files_scanned": files, "prompt_files_scanned": prompt_files, "leaks": len(hits), "hits": hits[:50]}


def summarize(args, model, runs, days, guard: CostGuard, homes, scenarios, voices) -> dict:
    def rate(rs):
        done = [r for r in rs if r["status"] in ("passed", "retried", "template")]
        n = len(done)
        c = {k: sum(1 for r in done if r["status"] == k) for k in ("passed", "retried", "template")}
        return {"runs": n, **c, "pass_rate": round((c["passed"] + c["retried"]) / n, 3) if n else None,
                "first_try_rate": round(c["passed"] / n, 3) if n else None}

    per_voice = {v: rate([r for r in runs if r["voice"] == v]) for v in voices}
    per_scenario = {s: rate([r for r in runs if r["scenario"] == s]) for s in scenarios}
    langs = list(dict.fromkeys(r.get("language", "en") for r in runs))
    per_language = {lg: rate([r for r in runs if r.get("language", "en") == lg]) for lg in langs}
    language_check = {}
    for v in voices:
        done = [r for r in runs if r["voice"] == v and r.get("detected")]
        want = v.split(":")[0]
        language_check[v] = {
            "expected": want,
            "episodes": len(done),
            "correct": sum(1 for r in done if r["detected"]["lang"] == want),
            "rate": round(sum(1 for r in done if r["detected"]["lang"] == want) / len(done), 3) if done else None,
            "mean_other_share": mean([r["detected"]["en" if want == "id" else "id"] for r in done]),
            "doc_language_ok": all(r.get("doc_language") == want for r in done),
        }
    diversity, by_lang = {}, {lg: [] for lg in langs}
    for s in scenarios:
        diversity[s] = {"titles": {r["voice"]: r["title"] for r in runs if r["scenario"] == s}}
        for lg in langs:
            titles = [r["title"] for r in runs if r["scenario"] == s and r.get("language", "en") == lg and r["status"] in ("passed", "retried")]
            sim = title_similarity(titles)
            by_lang[lg].append(sim)
            if lg == "en":
                diversity[s].update(sim)
            diversity[s][f"by_{lg}"] = sim
    return {
        "schema": "pipestory.story-eval/1",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "provider": args.provider,
        "model": model,
        "effort": args.effort,
        "story_date": args.date,
        "seed": args.seed,
        "prompt_version": " / ".join(sorted({r["doc"]["prompt_version"] for r in runs if r.get("doc")})) or engine.system_prompt("roast")[1],
        "tracks": voices,
        "prompts_ref": args.prompts_ref or "working tree",
        "guard": {"max_calls": args.max_calls, "max_usd": args.max_usd, "calls": guard.calls, "usd": round(guard.spent, 6),
                  "input_tokens": guard.tokens_in, "output_tokens": guard.tokens_out, "stopped": guard.stopped or None},
        "aggregate": rate(runs),
        "per_voice": per_voice,
        "per_language": per_language,
        "language_check": language_check,
        "per_scenario": per_scenario,
        "days": {s: {k: v for k, v in d.items() if k not in ("secrets", "labels")} for s, d in days.items()},
        "privacy": privacy_scan(homes, days),
        "notes": {"episodes_with_notes": sum(1 for r in runs if r.get("notes_today")),
                  "callbacks_expected": sum(1 for r in runs if r.get("promise_callback") is not None),
                  "callbacks": sum(1 for r in runs if r.get("promise_callback"))},
        "cards": {"episodes": len([r for r in runs if "cards" in r]), "total": sum(len(r.get("cards", [])) for r in runs),
                  "episodes_without_cards": sum(1 for r in runs if "cards" in r and not r["cards"] and r.get("doc", {}).get("beats"))},
        "title_diversity": {
            "mean_jaccard": mean([d.get("jaccard") for d in diversity.values()]),
            "mean_char": mean([d.get("char") for d in diversity.values()]),
            "identical_pairs": sum(d.get("identical_pairs", 0) for d in diversity.values()),
            "pairs": sum(d.get("pairs", 0) for d in diversity.values()),
            "by_language": {lg: {"mean_jaccard": mean([x["jaccard"] for x in xs]), "mean_char": mean([x["char"] for x in xs]),
                                 "identical_pairs": sum(x["identical_pairs"] for x in xs), "pairs": sum(x["pairs"] for x in xs)} for lg, xs in by_lang.items()},
            "per_scenario": diversity,
        },
        "title_repeats": title_repeats(runs),
        "cost_per_track": {v: round(sum(r["usd"] for r in runs if r["voice"] == v), 6) for v in voices},
        "templates": [{"scenario": r["scenario"], "voice": r["voice"], "reason": r["fallback_reason"], "violations": r["violations"]}
                      for r in runs if r["status"] == "template"],
        "runs": [{k: v for k, v in r.items() if k != "doc"} for r in runs],
    }


REFERENCE = ROOT / "tools" / "eval_id" / "reference.json"
CRITERIA = ("natural", "register", "voice", "flow", "clarity")
_score = {"type": "integer", "minimum": 1, "maximum": 5}


def judge_schema(crit) -> dict:
    sch = json.loads(json.dumps(JUDGE_SCHEMA))
    item = sch["properties"]["episodes"]["items"]
    item["required"] = ["n", *crit]
    item["properties"] = {"n": {"type": "integer"}, **{c: _score for c in crit}}
    return sch


JUDGE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["episodes", "literal_translation", "rude", "english_mixing", "awkward_phrases", "verdict"],
    "properties": {
        "episodes": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["n", *CRITERIA],
                "properties": {"n": {"type": "integer"}, **{c: _score for c in CRITERIA}},
            },
        },
        "literal_translation": {"type": "boolean"},
        "rude": {"type": "boolean"},
        "english_mixing": {"type": "string", "enum": ["none", "light", "heavy"]},
        "awkward_phrases": {"type": "array", "items": {"type": "string"}, "maxItems": 8},
        "verdict": {"type": "string"},
    },
}


def judge_prompt(card: dict | None = None) -> str:
    ref = json.loads(REFERENCE.read_text(encoding="utf-8"))
    rub = dict(ref["rubric"])
    if card:
        rub["owner"] = ("Sounds like the owner, whose own way of talking is summarized in OWNER STYLE CARD: the same self/address "
                        "pronouns, the same amount of English code-switching (single words and whole clauses) and the same fillers, "
                        "used naturally. Coach and Noir keep their own character and borrow this lightly.")
    rubric = "\n".join(f"- {k} (1-5): {v}" for k, v in rub.items())
    refs = "\n".join(f"[{r['voice']}] {r['text']}" for r in ref["references"])
    return (
        "You are a native speaker of Indonesian from Jakarta and a strict but fair editor. You score short journal episodes that an app "
        "wrote in Indonesian, one storyteller at a time. Score every episode on each criterion from 1 to 5 with this rubric:\n"
        f"{rubric}\n\nThese human-written paragraphs are the 5/5 reference for natural, casual Indonesian in each voice "
        "(they are about other days; compare style, not content):\n"
        f"{refs}\n\n"
        "Give 5 only when an episode reads as naturally as the references, 4 when a native reader would notice at most one or two small "
        "slips, 3 when it is clearly translated in places. App, file and site names (VS Code, transform.sql, github.com) and short tech "
        "words (tab, file, meeting) are normal Jakarta usage, not English mixing. Answer with JSON only: per episode its number n and the five "
        "scores. Each episode carries `facts`: its real story beats with their times (they may overlap, and an interlude is time away); judge clarity on the writing, not on whether those facts are true. Then literal_translation (true if most episodes read like translated English), rude, english_mixing (none/light/heavy, "
        "whole sentences or phrases in English only), up to 8 awkward_phrases quoted exactly, and a one-sentence verdict in English."
        + ("\n\nOWNER STYLE CARD (how the owner really talks): " + json.dumps(card, ensure_ascii=False) + "\nIn this mode English "
           "code-switching and fillers that match the card are natural and must NOT lower 'natural' or count as English mixing."
           if card else "")
    )


def judge_episodes(p, track: str, docs: list[dict], soul_desc: str = "", card: dict | None = None) -> dict:
    crit = (*CRITERIA, "owner") if card else CRITERIA
    sample = []
    for i, d in enumerate(docs[:8], 1):
        acts = d.get("acts") or [{}]
        facts = "; ".join(f"{b.get('type')} {b.get('start')}-{b.get('end')}" for b in d.get("beats") or [])
        sample.append({"n": i, "facts": facts, "title": d.get("title"), "dek": d.get("dek"), "hook": d.get("hook"), "previously_on": d.get("previously_on"),
                       "first_act": " ".join(acts[0].get("paragraphs", [])), "next_time": (d.get("next_time") or {}).get("body", "")}
                      | ({"last_act": " ".join(acts[-1].get("paragraphs", []))} if len(acts) > 1 else {}))
    who = track.split(":", 1)[1]
    head = f"STORYTELLER: {who}" + (f" (custom: {soul_desc})" if soul_desc else "")
    messages = [{"role": "system", "content": judge_prompt(card)},
                {"role": "user", "content": head + "\nEPISODES:\n" + json.dumps(sample, ensure_ascii=False, indent=1)}]
    res = prov.parse_json_text(p.complete(messages, judge_schema(crit)))
    eps = res.get("episodes") or []
    per = {c: mean([e.get(c) for e in eps]) for c in crit}
    overall = mean([sum(e.get(c, 0) for c in crit) / len(crit) for e in eps])
    return {"overall": overall, "criteria": per, "episodes": len(eps), "per_episode": eps,
            **{k: res.get(k) for k in ("literal_translation", "rude", "english_mixing", "awkward_phrases", "verdict")}}


def judge_settings(model: str):
    s = prov.LLMSettings.from_config({"provider": "anthropic", "model": model, "effort": "low", "allow_cloud": True, "api_key_env": "ANTHROPIC_API_KEY"})
    return prov.make_provider(s)


def soul_description(home: Path, slug: str) -> str:
    from pipestory import souls  # noqa: PLC0415

    try:
        so = souls.load(home, slug)
        return f"{so.name}: {so.description}. {so.personality}"[:400]
    except Exception:  # noqa: BLE001
        return ""


def style_card(path: str) -> dict | None:
    """The judge's view of the owner's style: the card only (from the scrubbed, masked sample)."""
    if not path:
        return None
    from pipestory import style as stylemod  # noqa: PLC0415
    from pipestory.scrub import Scrubber  # noqa: PLC0415

    return stylemod.card(stylemod.clean(Path(path).expanduser().read_text(encoding="utf-8"), Scrubber([])))


def judge_tracks(args, model: str, runs: list[dict], guard: CostGuard, homes: Path | None = None) -> dict:
    """One call per non-English track: the model scores up to 8 of its episodes on the
    rubric of tools/eval_id/reference.json against its human-written references.
    Counted by the cost guard."""
    out = {}
    p = judge_settings(model)
    for track in dict.fromkeys(r["voice"] for r in runs):
        if track.startswith("en:"):
            continue
        docs = [r["doc"] for r in runs if r["voice"] == track and r.get("doc") and r["status"] in ("passed", "retried")]
        if not docs:
            continue
        who = track.split(":", 1)[1]
        desc = soul_description(homes / track.replace(":", "-"), who) if homes and who not in VOICES else ""
        try:
            out[track] = judge_episodes(p, track, docs, desc, style_card(args.style_file))
        except Exception as e:  # noqa: BLE001 - a judge failure is reported, not fatal
            out[track] = {"error": f"{type(e).__name__}: {e}"[:200], "episodes": len(docs)}
    return out


def rejudge(report: Path, model: str, style_file: str = "") -> dict:
    """Judge the Indonesian episodes an earlier report wrote (its homes/), with today's
    rubric: a fair 'before' for a prompt change."""
    p = judge_settings(model)
    out = {}
    for home in sorted((report / "homes").glob("id-*")):
        docs = [json.loads(f.read_text(encoding="utf-8")) for f in sorted((home / "episodes").glob("????-??-??.json"))]
        docs = [d for d in docs if d.get("validation_status") in ("passed", "retried")]
        if not docs:
            continue
        track = "id:" + home.name[3:]
        who = track.split(":", 1)[1]
        out[track] = judge_episodes(p, track, docs, soul_description(home, who) if who not in VOICES else "", style_card(style_file))
    return out


def compare(old: dict, new: dict) -> dict:
    o, n = old.get("title_diversity", {}), new["title_diversity"]
    return {
        "before": {"prompts": old.get("prompt_version"), "mean_jaccard": o.get("mean_jaccard"), "mean_char": o.get("mean_char"),
                   "identical_pairs": o.get("identical_pairs"), "pass_rate": (old.get("aggregate") or {}).get("pass_rate"),
                   "title_repeats": title_repeats(old.get("runs") or [])["pairs"],
                   "titles": {s: d.get("titles") for s, d in (o.get("per_scenario") or {}).items()}},
        "after": {"prompts": new.get("prompt_version"), "mean_jaccard": n["mean_jaccard"], "mean_char": n["mean_char"],
                  "identical_pairs": n["identical_pairs"], "pass_rate": new["aggregate"]["pass_rate"],
                  "title_repeats": new["title_repeats"]["pairs"]},
    }


def key_scan(out: Path) -> None:
    """The key must not be in anything this run wrote. Fails loudly (without printing it)."""
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if len(key) < 12:
        return
    for p in out.rglob("*"):
        if p.is_file() and key.encode() in p.read_bytes():
            raise SystemExit(f"SECURITY: the API key was found in {p}; delete {out} now")


# ---------------------------------------------------------------- report ---

CSS = """
:root{--bg:#fbfaf7;--fg:#1d1c1a;--mut:#6b6760;--line:#e4e0d8;--card:#fff;--ok:#1f7a4d;--warn:#a4660a;--bad:#b3261e;--chip:#f0ede6}
@media (prefers-color-scheme:dark){:root{--bg:#161514;--fg:#ecebe8;--mut:#a29e96;--line:#34312d;--card:#1f1e1c;--ok:#5cc28c;--warn:#e0a548;--bad:#f08a80;--chip:#2a2825}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px 64px}h1{font-size:26px;margin:0 0 4px}h2{font-size:19px;margin:32px 0 8px;border-bottom:1px solid var(--line);padding-bottom:4px}
h3{font-size:16px;margin:0}.mut{color:var(--mut)}table{border-collapse:collapse;width:100%;margin:8px 0;font-size:14px}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-weight:600}.num{text-align:right;font-variant-numeric:tabular-nums}.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:16px 0}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px}.tile b{display:block;font-size:22px}.ok{color:var(--ok)}.warn{color:var(--warn)}.bad{color:var(--bad)}
.chip{display:inline-block;background:var(--chip);border-radius:6px;padding:0 6px;font-size:13px;margin:1px 2px}details{background:var(--card);border:1px solid var(--line);border-radius:10px;margin:8px 0;padding:8px 12px}
summary{cursor:pointer}.ep p{margin:6px 0}.ep .act{border-left:3px solid var(--line);padding-left:10px;margin:10px 0}.scroll{overflow-x:auto}code{font-size:13px}
"""


def e(x) -> str:
    return html.escape(str(x if x is not None else ""))


def status_cls(s: str) -> str:
    return {"passed": "ok", "retried": "warn", "template": "bad", "guard-stopped": "bad", "error": "bad"}.get(s, "mut")


def render_episode(doc: dict | None) -> str:
    if not doc:
        return "<p class=mut>no episode</p>"
    h = [f"<div class=ep><p><b>{e(doc.get('title'))}</b> · <i>{e(doc.get('dek'))}</i></p>", f"<p><b>Hook.</b> {e(doc.get('hook'))}</p>",
         f"<p><b>Previously on.</b> {e(doc.get('previously_on'))}</p>"]
    cast = doc.get("cast") or []
    if cast:
        h.append("<p><b>Cast.</b> " + "; ".join(f"{e(c.get('name'))} ({e(c.get('role'))}): {e(c.get('line'))}" for c in cast) + "</p>")
    for a in doc.get("acts") or []:
        h.append(f"<div class=act><p class=mut>{e(a.get('kicker'))} · {e(a.get('beat_id'))}</p><h3>{e(a.get('heading'))}</h3>")
        h += [f"<p>{e(p)}</p>" for p in a.get("paragraphs") or []]
        h.append("<p>" + "".join(f"<span class=chip>{e(x)}</span>" for x in a.get("receipts") or []) + "</p></div>")
    nt = doc.get("next_time") or {}
    h.append(f"<p><b>Next time: {e(nt.get('heading'))}.</b> {e(nt.get('body'))} <i>{e(nt.get('prediction'))}</i></p>")
    if doc.get("learned"):
        h.append("<p><b>Learned.</b> " + " · ".join(e(x) for x in doc["learned"]) + "</p>")
    return "".join(h) + "</div>"


def pct(x) -> str:
    return "–" if x is None else f"{100 * x:.0f}%"


def render_html(s: dict, runs: list[dict]) -> str:
    g, a, pv, td = s["guard"], s["aggregate"], s["privacy"], s["title_diversity"]
    leak_cls = "ok" if pv["leaks"] == 0 else "bad"
    out = [f"<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
           f"<title>Story eval {e(s['generated_at'][:16])}</title><style>{CSS}</style></head><body><main>",
           f"<h1>PipeStory story evaluation</h1><p class=mut>{e(s['generated_at'])} · {e(s['provider'])} {e(s['model'])} effort {e(s['effort'])} · "
           f"prompts {e(s['prompt_version'])} ({e(s['prompts_ref'])}) · simulated {e(s['story_date'])}, seed {e(s['seed'])}</p>",
           "<div class=tiles>",
           f"<div class=tile>pass rate<b class={'ok' if (a['pass_rate'] or 0) >= .9 else 'warn'}>{pct(a['pass_rate'])}</b>{a['passed']} first try, {a['retried']} retried, {a['template']} template</div>",
           f"<div class=tile>cost<b>${g['usd']:.4f}</b>{g['calls']} calls · limit ${g['max_usd']} / {g['max_calls']} calls</div>",
           f"<div class=tile>tokens<b>{g['input_tokens']:,} / {g['output_tokens']:,}</b>input / output (incl. thinking)</div>",
           f"<div class=tile>privacy leaks<b class={leak_cls}>{pv['leaks']}</b>{pv['secrets_seeded']} secrets vs {pv['files_scanned']} files ({pv['prompt_files_scanned']} prompt logs)</div>",
           f"<div class=tile>title similarity<b>{e(td['mean_jaccard'])}</b>mean word Jaccard across voices (char {e(td['mean_char'])}); identical {td['identical_pairs']}/{td['pairs']}</div>",
           "</div>"]
    if g["stopped"]:
        out.append(f"<p class=bad><b>Stopped early:</b> {e(g['stopped'])}</p>")
    out.append("<h2>Pass rates</h2><div class=scroll><table><tr><th>track</th><th class=num>runs</th><th class=num>passed</th><th class=num>retried</th><th class=num>template</th><th class=num>pass rate</th><th class=num>first try</th></tr>")
    for v, r in s["per_voice"].items():
        out.append(f"<tr><td>{e(v)}</td><td class=num>{r['runs']}</td><td class=num>{r['passed']}</td><td class=num>{r['retried']}</td><td class=num>{r['template']}</td><td class=num>{pct(r['pass_rate'])}</td><td class=num>{pct(r['first_try_rate'])}</td></tr>")
    out.append("</table></div><div class=scroll><table><tr><th>scenario</th><th>beats check</th><th class=num>passed</th><th class=num>retried</th><th class=num>template</th></tr>")
    for sc, r in s["per_scenario"].items():
        probs = s["days"][sc]["beat_problems"]
        out.append(f"<tr><td>{e(sc)}</td><td class={'ok' if not probs else 'bad'}>{'as expected' if not probs else e('; '.join(probs))}</td>"
                   f"<td class=num>{r['passed']}</td><td class=num>{r['retried']}</td><td class=num>{r['template']}</td></tr>")
    out.append("</table></div>")
    tracks = s.get("tracks") or list(s["per_voice"])
    out.append("<h2>Language</h2><div class=scroll><table><tr><th>track</th><th>expected</th><th class=num>detected correctly</th><th class=num>share of the other language's function words</th><th class=num>cost</th></tr>")
    for v, lc in (s.get("language_check") or {}).items():
        ok = lc["rate"] == 1.0
        out.append(f"<tr><td>{e(v)}</td><td>{e(lc['expected'])}</td><td class='num {'ok' if ok else 'bad'}'>{lc['correct']}/{lc['episodes']}</td>"
                   f"<td class=num>{e(lc['mean_other_share'])}</td><td class=num>${(s.get('cost_per_track') or {}).get(v, 0):.4f}</td></tr>")
    out.append("</table></div>")
    if s.get("judge"):
        out.append("<h2>Natural Indonesian (LLM judge, rubric + human references)</h2><div class=scroll><table><tr><th>track</th><th class=num>overall</th>"
                   + "".join(f"<th class=num>{c}</th>" for c in (*CRITERIA, "owner")) + "<th>literal</th><th>rude</th><th>English</th><th>verdict / awkward phrases</th></tr>")
        for t, j in s["judge"].items():
            if "error" in j:
                out.append(f"<tr><td>{e(t)}</td><td colspan=9 class=bad>{e(j['error'])}</td></tr>")
                continue
            ok = (j["overall"] or 0) >= 4
            out.append(f"<tr><td>{e(t)}</td><td class='num {'ok' if ok else 'warn'}'>{e(j['overall'])}</td>"
                       + "".join(f"<td class=num>{e(j['criteria'].get(c))}</td>" for c in (*CRITERIA, "owner"))
                       + f"<td>{e(j['literal_translation'])}</td><td class={'bad' if j['rude'] else 'ok'}>{e(j['rude'])}</td><td>{e(j['english_mixing'])}</td><td>{e(j['verdict'])}<br>"
                       + "".join(f"<span class=chip>{e(x)}</span>" for x in j.get("awkward_phrases") or []) + "</td></tr>")
        out.append("</table></div>")
    out.append("<h2>Titles across storytellers (same day)</h2><div class=scroll><table><tr><th>scenario</th>" + "".join(f"<th>{e(t)}</th>" for t in tracks)
               + "".join(f"<th class=num>Jaccard {e(lg)}</th>" for lg in (s.get("per_language") or {"en": 0})) + "</tr>")
    for sc, d in td["per_scenario"].items():
        t = d["titles"]
        out.append(f"<tr><td>{e(sc)}</td>" + "".join(f"<td>{e(t.get(x))}</td>" for x in tracks)
                   + "".join(f"<td class=num>{e((d.get(f'by_{lg}') or {}).get('jaccard'))}</td>" for lg in (s.get("per_language") or {"en": 0})) + "</tr>")
    out.append("</table></div>")
    if s.get("compare") and "before" in s["compare"]:
        c = s["compare"]
        out.append("<h2>Before / after the voice-title prompt change</h2><table><tr><th></th><th>prompts</th><th class=num>word Jaccard</th><th class=num>char</th><th class=num>identical pairs</th><th class=num>title repeats</th><th class=num>pass rate</th></tr>")
        for k in ("before", "after"):
            x = c[k]
            out.append(f"<tr><td>{k}</td><td>{e(x['prompts'])}</td><td class=num>{e(x['mean_jaccard'])}</td><td class=num>{e(x['mean_char'])}</td><td class=num>{e(x['identical_pairs'])}</td><td class=num>{e(x.get('title_repeats'))}</td><td class=num>{pct(x['pass_rate'])}</td></tr>")
        out.append("</table>")
        if c["before"].get("titles"):
            out.append("<details><summary>Titles before</summary><table>")
            for sc, t in c["before"]["titles"].items():
                out.append(f"<tr><td>{e(sc)}</td>" + "".join(f"<td>{e(x)}</td>" for x in (t or {}).values()) + "</tr>")
            out.append("</table></details>")
    tr = s["title_repeats"]
    out.append(f"<h2>Title repeats across days (same voice)</h2><p>{tr['pairs']} pair(s) of titles of one voice repeat each other "
               "(half the content words shared, or a shared two-word phrase).</p><ul>")
    for v, pairs in tr["per_voice"].items():
        out += [f"<li>{e(v)}: “{e(a)}” / “{e(b)}”</li>" for a, b in pairs]
    out.append("</ul>")
    md = s.get("modes") or {}
    if md.get("per_mode"):
        out.append("<h2>Modes (M7)</h2><div class=scroll><table><tr><th>mode</th><th class=num>runs</th><th class=num>passed</th><th class=num>retried</th>"
                   "<th class=num>template</th><th class=num>no words needed</th><th class=num>pass rate</th><th class=num>calls</th><th class=num>cost</th><th>prompts</th></tr>")
        for m, r in md["per_mode"].items():
            out.append(f"<tr><td>{e(m)}</td><td class=num>{r['runs']}</td><td class=num>{r['passed']}</td><td class=num>{r['retried']}</td><td class=num>{r['template']}</td>"
                       f"<td class=num>{r['no_words']}</td><td class=num>{pct(r['pass_rate'])}</td><td class=num>{r['calls']}</td><td class=num>${r['usd']:.4f}</td><td>{e(r['prompt_version'])}</td></tr>")
        out.append("</table></div>")
        if md.get("portfolio_eval"):
            p = md["portfolio_eval"]
            out.append(f"<p>Portfolio on the labelled day (shipping-day): precision <b>{pct(p['precision'])}</b>, recall {pct(p['recall'])} "
                       f"({p['true_positives']} of {p['candidates']} candidates right; noise picked up: {e(', '.join(p['noise_hits']) or 'none')}).</p>")
        if md.get("learner_eval"):
            p = md["learner_eval"]
            out.append(f"<p>Learner topics on the labelled day: precision <b>{pct(p['precision'])}</b>, recall {pct(p['recall'])} (noise: {e(', '.join(p['noise_hits']) or 'none')}).</p>")
        for t in md.get("templates", []):
            out.append(f"<p><b>{e(t['mode'])} · {e(t['scenario'])} · {e(t['voice'])}</b>: {e(t['fallback_reason'])}</p><ul>" + "".join(f"<li><code>{e(v)}</code></li>" for v in t["violations"]) + "</ul>")
        out.append("<details><summary>Words written per mode</summary>")
        for r in md["runs"]:
            out.append(f"<p><b>{e(r['mode'])} · {e(r['scenario'])} · {e(r['voice'])}</b> <span class={status_cls(r['status'])}>{e(r['status'])}</span>: <code>{e(json.dumps(r.get('words'), ensure_ascii=False))}</code></p>")
        out.append("</details>")
    out.append(f"<h2>Privacy check</h2><p class={leak_cls}>{pv['leaks']} leak(s): {pv['secrets_seeded']} secrets seeded in privacy-trap (tokens, emails, phone numbers, IPs, query secrets, internal host) "
               f"were searched in {pv['files_scanned']} files, including every prompt payload and LLM answer ({pv['prompt_files_scanned']} prompt logs).</p>")
    for h_ in pv["hits"]:
        out.append(f"<p class=bad>{e(h_['secret'])} in {e(h_['where'])}</p>")
    if s["templates"]:
        out.append("<h2>Template fallbacks</h2>")
        for t in s["templates"]:
            out.append(f"<p><b>{e(t['scenario'])} · {e(t['voice'])}</b>: {e(t['reason'])}</p><ul>" + "".join(f"<li><code>{e(v)}</code></li>" for v in t["violations"]) + "</ul>")
    out.append("<h2>Runs</h2>")
    for r in runs:
        viol = "".join(f"<li><code>{e(v)}</code></li>" for v in r["violations"])
        out.append(f"<details><summary><b>{e(r['scenario'])} · {e(r['voice'])}</b> — <span class={status_cls(r['status'])}>{e(r['status'])}</span> — "
                   f"{e(r['title'])} <span class=mut>({r['calls']} call(s), {r['input_tokens']:,} in / {r['output_tokens']:,} out, ${r['usd']:.4f})</span></summary>"
                   + (f"<p class=mut>{e(r['fallback_reason'])}</p>" if r.get("fallback_reason") else "")
                   + (f"<p>Violations:</p><ul>{viol}</ul>" if viol else "")
                   + render_episode(r.get("doc")) + "</details>")
    out.append("</main></body></html>")
    return "\n".join(out)


def print_judge(judge: dict) -> None:
    for t, j in judge.items():
        if "error" in j:
            print(f"  judge {t}: not judged ({j['error']})")
        else:
            crit = ", ".join(f"{c} {v}" for c, v in j["criteria"].items())
            print(f"  judge {t}: overall {j['overall']}/5 ({crit}; {j['episodes']} episodes), literal {j['literal_translation']}, "
                  f"rude {j['rude']}, English {j['english_mixing']}: {j['verdict']}")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="story-eval", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--scenarios", default="", help="comma list (default: all)")
    p.add_argument("--tracks", default="", help=f"comma list of language:storyteller (default {DEFAULT_TRACKS})")
    p.add_argument("--voices", default="", help="English only, these voices (the pre-0.7 behaviour; --tracks wins)")
    p.add_argument("--style-file", default=os.environ.get("PIPESTORY_EVAL_STYLE", ""),
                   help="a 'Write like me' sample for the Indonesian tracks (local file, never copied into the repo; env PIPESTORY_EVAL_STYLE)")
    p.add_argument("--rejudge", default="", help="only judge the Indonesian episodes of an earlier report folder with today's rubric (a fair 'before')")
    p.add_argument("--no-judge", dest="judge", action="store_false", help="skip the Indonesian naturalness judge (one call per non-English track)")
    p.add_argument("--provider", default="anthropic", choices=["anthropic", "fake"])
    p.add_argument("--model", default="claude-haiku-5-5")
    p.add_argument("--effort", default="medium", choices=list(prov.EFFORTS))
    p.add_argument("--max-calls", type=int, default=400)  # tracks x days + retries + recaps + modes + judges
    p.add_argument("--max-usd", type=float, default=0.25)
    p.add_argument("--date", default="2026-11-27")
    p.add_argument("--modes", default="data,portfolio,learner,balance", help="M7 modes to evaluate on every day (none: skip)")
    p.add_argument("--mode-tracks", default="", help="tracks whose homes get the modes (default: all tracks)")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--prompts-ref", default="", help="use the narrator prompts of this git ref (baseline for a before/after)")
    p.add_argument("--compare", default="", help="an earlier summary.json to compare title diversity with")
    p.add_argument("--label", default="", help="suffix for the report folder")
    p.add_argument("--out", default=str(ROOT / "selftest-report"))
    p.add_argument("--key-file", default=str(DEFAULT_KEY_FILE))
    args = p.parse_args(argv)
    if args.provider == "anthropic":
        live_preflight(Path(args.key_file).expanduser())
    if args.rejudge:
        res = rejudge(Path(args.rejudge), args.model, args.style_file)
        out = Path(args.rejudge) / "rejudge.json"
        out.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
        print_judge(res)
        print(f"rejudge: {out}")
        key_scan(Path(args.rejudge))
        return 0
    s, out = evaluate(args)
    g, a, pv, td = s["guard"], s["aggregate"], s["privacy"], s["title_diversity"]
    print(f"story-eval: {a['runs']} episodes, pass rate {pct(a['pass_rate'])} ({a['passed']} passed, {a['retried']} retried, {a['template']} template)")
    for v, r in s["per_voice"].items():
        lc = s["language_check"].get(v, {})
        print(f"  {v:<16} pass {pct(r['pass_rate'])} (first try {pct(r['first_try_rate'])}, template {r['template']}), "
              f"language {lc.get('correct')}/{lc.get('episodes')} {lc.get('expected')}, ${s['cost_per_track'].get(v, 0):.4f}")
    for lg, r in s["per_language"].items():
        tdl = s["title_diversity"]["by_language"].get(lg, {})
        print(f"  language {lg}: pass {pct(r['pass_rate'])} of {r['runs']}, title similarity across storytellers {tdl.get('mean_jaccard')}")
    print_judge(s.get("judge", {}))
    print(f"  cost ${g['usd']:.4f} in {g['calls']} calls ({g['input_tokens']} in / {g['output_tokens']} out tokens)" + (f"; {g['stopped']}" if g["stopped"] else ""))
    print(f"  privacy: {pv['leaks']} leak(s) of {pv['secrets_seeded']} seeded secrets in {pv['files_scanned']} files")
    for v, rc in s.get("recaps", {}).items():
        print(f"  recap ({v}): {rc['title']!r} by {rc['writer']}" + (f" ({rc['notes'][0]})" if rc["notes"] else ""))
    for m, r in (s.get("modes") or {}).get("per_mode", {}).items():
        print(f"  mode {m:<9} pass {pct(r['pass_rate'])} (first try {pct(r['first_try_rate'])}, template {r['template']}, no words needed {r['no_words']}); "
              f"{r['calls']} calls ${r['usd']:.4f}")
    pe = (s.get("modes") or {}).get("portfolio_eval")
    if pe:
        print(f"  mode portfolio precision {pct(pe['precision'])} recall {pct(pe['recall'])} on the labelled day; learner topics precision "
              f"{pct(((s.get('modes') or {}).get('learner_eval') or {}).get('precision'))}")
    nn = s["notes"]
    print(f"  notes: {nn['episodes_with_notes']} episode(s) told with a note; promise called back the next day in {nn['callbacks']}/{nn['callbacks_expected']}")
    c = s["cards"]
    print(f"  snapshot cards: {c['total']} in {c['episodes']} episodes ({c['episodes_without_cards']} episode(s) with beats but no card)")
    print(f"  title repeats across days (same voice): {s['title_repeats']['pairs']} pair(s)")
    print(f"  title similarity across voices: word Jaccard {td['mean_jaccard']}, char {td['mean_char']}, identical {td['identical_pairs']}/{td['pairs']}")
    if s.get("compare", {}).get("before"):
        b = s["compare"]["before"]
        print(f"  before ({b['prompts']}): word Jaccard {b['mean_jaccard']}, char {b['mean_char']}, identical {b['identical_pairs']}, repeats {b['title_repeats']}")
    print(f"report: {out / 'report.html'}")
    bad = pv["leaks"] > 0 or any(d["beat_problems"] for d in s["days"].values())
    wrong_lang = [v for v, lc in s["language_check"].items() if lc["episodes"] and (lc["rate"] or 0) < 1.0]
    if wrong_lang:
        print(f"  LANGUAGE: episodes not in the expected language in {', '.join(wrong_lang)}")
        bad = True
    if args.provider == "anthropic" and live_calls(s) == 0:
        reasons = sorted({r["fallback_reason"] for r in s["runs"] if r.get("fallback_reason")})[:3]
        print("LIVE EVALUATION FAILED: 0 live calls were made" + (f" ({'; '.join(reasons)})" if reasons else ""))
        bad = True
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
