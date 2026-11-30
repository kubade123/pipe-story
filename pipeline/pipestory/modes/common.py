"""Shared plumbing of the episode modes (M7, PRD §3.4): the storyteller call
with logging, cloud gating, fact check, one retry and template fallback; the
voice of the day; notes; strings in English and Indonesian.

Facts are deterministic (SQL/Python over silver and gold); a mode's LLM only
writes words around them, and those words pass the same fact checker as
episodes (`narrator/facts.py`). Every request is written to
logs/prompts/<date>/ before anything is sent."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from ..config import Config, Paths

PROMPTS = Path(__file__).parent / "prompts"
MODES = ("data", "portfolio", "learner", "balance")
ALL_MODES = ("story",) + MODES
VOICES = ("roast", "coach", "noir")


class ModeError(Exception):
    pass


# ---------------------------------------------------------------- strings --
# The words of the built-in pages live in the shared translation files
# (locales/<code>.json, "story.modes.*"), like every other story text.


def t(key: str, lang: str = "en", **kw) -> str:
    from .. import i18n  # noqa: PLC0415

    return i18n.t(f"story.modes.{key}", lang, **kw)


def language(cfg: Config) -> str:
    """What the stories (and so the modes) are written in: [language] stories."""
    from .. import i18n  # noqa: PLC0415

    return i18n.story_language(cfg)


def localize(v, lang: str, style: str = "short"):
    """Durations stored as '4h 40m' -> the page's language ('4 j 40 m' short, '4 jam 40 menit' long)."""
    from .. import i18n  # noqa: PLC0415

    if lang == "en":
        return v
    if isinstance(v, dict):
        return {k: localize(x, lang, style) for k, x in v.items()}
    if isinstance(v, list):
        return [localize(x, lang, style) for x in v]
    if isinstance(v, str):
        return i18n.localize_duration(v, lang, style)
    return v


# ------------------------------------------------------------ voice + data --


def voice_of_day(home: Path, cfg: Config, d: date, voice: str | None = None) -> str:
    """The voice the day's story is in (modes follow it), else the default voice."""
    if voice:
        return voice
    try:
        v = json.loads((Paths(home).episodes / f"{d.isoformat()}.json").read_text(encoding="utf-8")).get("voice")
        if v:
            return str(v)
    except (OSError, ValueError):
        pass
    return str((cfg.narrator or {}).get("default_voice") or "roast").lower()


def notes_of_day(con, cfg: Config, d: date) -> tuple[list[dict], bool]:
    """(scrubbed notes of D, soften?) - voice notes feed every mode (M4 rules)."""
    from ..notes import for_input  # noqa: PLC0415

    today, recent = for_input(con, cfg, d)
    moods = [n["mood"] for n in today if n.get("mood")] or [n["mood"] for n in recent[:1] if n.get("mood")]
    return today, bool(moods) and moods[-1] in ("negative", "mixed")


def mode_settings(cfg: Config) -> dict:
    m = dict(cfg.modes or {})
    return {
        "show_balance": bool(m.get("show_balance", True)),
        "learning_domains": [str(x) for x in (m.get("learning_domains") or []) if isinstance(x, str)],
    }


# --------------------------------------------------------------- prompts ---


def _prompt_file(name: str) -> tuple[str, str]:
    raw = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    head, _, body = raw.partition("\n---\n")
    version = head.split(":", 1)[1].strip() if head.startswith("version:") else name
    return body.strip(), version


def tone(voice: str, soften: bool, soul=None, scrub=None) -> tuple[str, str]:
    """One paragraph of tone for the voice (tones.md: `## roast` sections), or the
    owner's own storyteller (its soul, in the same delimited block as episodes)."""
    if soul is not None:
        from .. import souls as soulmod  # noqa: PLC0415

        return soulmod.prompt_section(soul, scrub)
    body, ver = _prompt_file("tones")
    parts = dict(re.findall(r"^## (\S+)\n(.*?)(?=^## |\Z)", body, re.S | re.M))
    text = (parts.get(voice) or parts["coach"]).strip()
    if soften and voice == "roast":
        text += "\n" + parts.get("soften", "").strip()
    return text, ver


def system_prompt(mode: str, voice: str, soften: bool, lang: str, soul=None, scrub=None) -> tuple[str, str]:
    """base rules + the mode + the tone (a built-in voice or a soul) + the story language's rules."""
    from .. import i18n  # noqa: PLC0415

    base, bv = _prompt_file("base")
    body, mv = _prompt_file(mode)
    tn, tv = tone(voice, soften, soul, scrub)
    rules = i18n.get("narrator.rules", lang)
    lv = i18n.get("narrator.version", lang)
    head = f"TONE ({voice}):\n{tn}" if soul is None else tn
    return f"{base}\n\n{body}\n\n{head}\n\n{rules}", f"{bv}+{mv}+{tv}+{lv}"


# ----------------------------------------------------------- validation ----

PREACHY = re.compile(r"\b(you should|you must|you need to|you have to|stop being|never again|kamu harus|anda harus|jangan pernah)\b", re.I)


def text_errors(words: dict, inp: dict) -> list[str]:
    """Every time, duration, count and percentage in the words must be in INPUT."""
    from ..narrator import facts  # noqa: PLC0415

    a = facts.allowed_facts(inp)
    errs: list[str] = []
    for path, text in facts.text_fields(words):
        errs += facts.check_text(path, text, a)
    avoid = [w for w in ((inp.get("profile") or {}).get("avoid_topics") or []) if isinstance(w, str) and w.strip()]
    blob = " ".join(x for _, x in facts.text_fields(words)).lower()
    for w in avoid:
        if re.search(rf"\b{re.escape(w.lower())}\b", blob):
            errs.append(f"mentions an avoided topic: {w!r}")
    return errs


def id_errors(items: list[dict], key: str, allowed: set[str], where: str, unique: bool = True) -> list[str]:
    errs, seen = [], set()
    for i, it in enumerate(items):
        v = it.get(key)
        if v not in allowed:
            errs.append(f"{where}[{i}].{key} {v!r} is not one of {sorted(allowed)}")
        elif unique and v in seen:
            errs.append(f"{where}[{i}].{key} {v!r} is used twice")
        seen.add(v)
    return errs


# ------------------------------------------------------------ the LLM ------


@dataclass
class Words:
    words: dict | None
    status: str  # passed | retried | template
    notes: list[str] = field(default_factory=list)
    fallback_reason: str | None = None
    provider: str | None = None
    model: str | None = None
    prompt_version: str = ""
    calls: int = 0


def user_message(mode: str, inp: dict) -> str:
    return f"Write the {mode} page of this day. Answer with the JSON object only.\n\nINPUT:\n" + json.dumps(inp, ensure_ascii=False, indent=1)


def retry_message(errs: list[str]) -> str:
    lines = "\n".join(f"- {e}" for e in errs[:25])
    return (
        f"The checker rejected that answer:\n{lines}\n\nRewrite the WHOLE answer as one JSON object with the same keys, fixing every problem. "
        "Use only times, durations, counts and percentages that appear in INPUT, copied exactly, and only the ids given. When unsure, use words instead of numbers."
    )


def write_words(paths: Paths, cfg: Config, d: date, mode: str, inp: dict, schema: dict, check, log=print, soul=None, scrub=None) -> Words:
    """Ask the storyteller for a mode's words. Never raises: any problem -> template (words None)."""
    import jsonschema  # noqa: PLC0415

    from ..narrator.engine import cloud_approved  # noqa: PLC0415
    from ..narrator.providers import LLMSettings, ProviderError, make_provider, parse_json_text  # noqa: PLC0415

    system, pv = system_prompt(mode, inp.get("voice", "coach"), bool(inp.get("soften")), inp.get("language", "en"), soul, scrub)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user_message(mode, inp)}]
    logdir = paths.prompt_logs / d.isoformat()
    stamp = datetime.now().strftime("%H%M%S")

    def plog(name: str, payload: dict) -> Path:
        logdir.mkdir(parents=True, exist_ok=True)
        p = logdir / f"{stamp}-mode-{mode}-{name}.json"
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        return p

    def fallback(reason: str, notes=None, calls=0, s=None) -> Words:
        log(f"  {mode}: built-in words ({reason})")
        return Words(None, "template", notes or [], reason, s.provider if s else None, "template", pv, calls)

    try:
        s = LLMSettings.from_config(cfg.llm)
    except ProviderError as e:
        plog("payload", {"provider": None, "messages": messages})
        return fallback(str(e))
    prov = make_provider(s)
    plog("payload", {"provider": s.provider, "model": s.model, "endpoint": prov.endpoint, "leaves_this_pc": s.is_cloud,
                     "request": prov.request_body(messages, schema)})
    if s.provider == "none":
        return fallback("no storyteller is selected", s=s)
    if s.is_cloud and not (s.allow_cloud and cloud_approved(paths, s)):
        return fallback(f"{s.provider} sends data off this PC and is not allowed and approved yet (Settings > Storyteller)", s=s)
    notes: list[str] = []
    for attempt in (1, 2):
        try:
            text = prov.complete(messages, schema)
        except ProviderError as e:
            plog(f"attempt{attempt}", {"error": str(e)})
            return fallback(f"{s.provider}: {e}", notes, attempt, s)
        except Exception as e:  # noqa: BLE001 - any provider crash falls back
            plog(f"attempt{attempt}", {"error": repr(e)})
            return fallback(f"{s.provider} failed: {type(e).__name__}: {e}", notes, attempt, s)
        try:
            words = parse_json_text(text)
            jsonschema.validate(words, schema)
            errs = check(words, inp)
        except ValueError as e:
            words, errs = None, [f"not valid JSON: {e}"]
        except jsonschema.ValidationError as e:
            words, errs = None, [f"schema: {'/'.join(str(p) for p in e.absolute_path) or '(root)'}: {e.message}"[:300]]
        plog(f"attempt{attempt}", {"response": text, "violations": errs, "usage": prov.last_usage})
        if not errs:
            return Words(words, "passed" if attempt == 1 else "retried", notes, None, s.provider, s.model, pv, attempt)
        notes = [f"attempt {attempt}: {e}" for e in errs[:20]]
        log(f"  {mode}: attempt {attempt} rejected ({len(errs)} problem(s)): {errs[0]}")
        messages = messages + [{"role": "assistant", "content": text}, {"role": "user", "content": retry_message(errs)}]
    return fallback("the words failed the fact check twice", notes, 2, s)


# ---------------------------------------------------------------- files ----


def atomic_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def now_iso() -> str:
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
