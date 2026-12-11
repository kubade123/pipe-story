"""Episode modes (M7, PRD §3.4, FR-18): the same day read as Data, Portfolio,
Learner or Balance. Story stays the default (built every morning); the other
modes are built the first time they are opened, then cached:

  episodes/modes/YYYY-MM-DD.<mode>.json   what the app (and the phone) shows
  gold_episodes (story_date, mode)        the warehouse copy

A mode is rebuilt only when its input changes (input hash: facts, voice,
language, prompt version) or on regenerate (--force). The owner's decisions
(portfolio confirmations, review answers) are files of their own and are laid
over the cached page when it is read, so a rebuild never loses them.
See docs/MODES.md."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from .. import db
from ..config import Config, Paths
from ..ingest import now_utc
from ..scrub import Scrubber
from . import balance, common, data, extract, learner, portfolio
from .common import ALL_MODES, MODES, ModeError, atomic_json, language, mode_settings, notes_of_day, read_json, voice_of_day

SCHEMAS = {"data": data.SCHEMA, "portfolio": portfolio.SCHEMA, "learner": learner.SCHEMA, "balance": balance.SCHEMA}


def mode_file(home: Path, d: date, mode: str) -> Path:
    return Paths(home).episodes / "modes" / f"{d.isoformat()}.{mode}.json"


def available(home: Path, d: date) -> list[str]:
    """Modes already built for D (the story is always first when it exists)."""
    out = ["story"] if (Paths(home).episodes / f"{d.isoformat()}.json").exists() else []
    return out + [m for m in MODES if mode_file(home, d, m).exists()]


def _story_row(con, d: date) -> tuple[int | None, str | None]:
    r = con.execute("SELECT episode_no, title FROM gold_episodes WHERE story_date = ? AND mode = 'story' ORDER BY part", [d]).fetchone()
    return (r[0], r[1]) if r else (None, None)


def _base(cfg: Config, d: date, mode: str, voice: str, lang: str, soften: bool, notes_today: list[dict], soul=None) -> dict:
    from ..narrator.engine import _scrub_profile, date_label  # noqa: PLC0415

    wd, dl = date_label(d, lang)
    base = {"mode": mode, "story_date": d.isoformat(), "weekday": wd, "date": dl, "voice": voice, "language": lang,
            "profile": _scrub_profile(cfg.profile or {}, Scrubber(cfg.internal_hostnames))}
    if notes_today:
        base["notes_today"] = notes_today
    if soften:
        base["soften"] = True
    if soul is not None and soul.avoid_topics:  # the soul's own "never mention" words, checked like the profile's
        sc = Scrubber(cfg.internal_hostnames)
        base["profile"]["avoid_topics"] = list(dict.fromkeys([*base["profile"].get("avoid_topics", []), *(sc.scrub_text(x) for x in soul.avoid_topics)]))
    return base


def _ihash(inp: dict, pv: str) -> str:
    return hashlib.sha256(json.dumps([inp, pv], sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


@dataclass
class Plan:
    """A mode's facts, the storyteller input, and how to finish the page."""

    facts: dict
    inp: dict | None  # None: nothing for the storyteller to write
    template: callable
    finish: callable


def _plan(con, home: Path, cfg: Config, d: date, mode: str, base: dict, lang: str, soften: bool) -> Plan:
    ms = mode_settings(cfg)
    if mode == "data":
        f = data.build(con, cfg, d, base.get("notes_today", []), lang)
        inp = None if f["empty"] else data.llm_input(f, base)
        return Plan(f, inp, lambda: data.template(f, lang), lambda w: f | {"commentary": w["commentary"]})
    if mode == "portfolio":
        extract.ensure_days(con, cfg, d, 1, ms["learning_domains"])
        cands = portfolio.candidates(con, d, base.get("notes_today", []))
        ctx = {}
        pw = extract.phone_work_sec(con, d)
        if pw >= 60:
            ctx["phone_work_time"] = data.fmt_dur(pw)
        f = {"candidates": cands, "context": ctx, "periods": portfolio.period_keys(d)}
        inp = portfolio.llm_input(cands, base, ctx) if cands else None

        def finish(w):
            by = {e["candidate_id"]: e for e in w["entries"]}
            return {"entries": [c | {"title": by[c["candidate_id"]]["title"], "summary": by[c["candidate_id"]]["summary"]} for c in cands],
                    "context": ctx, "periods": f["periods"]}

        return Plan(f, inp, lambda: portfolio.template(cands, lang), finish)
    if mode == "learner":
        extract.ensure_days(con, cfg, d, 30, ms["learning_domains"])
        extract.rebuild_dim_skill(con)
        topics = extract.load_topics(con, d)
        lvd = extract.learning_vs_doing(con, cfg, d)
        f = {"topics": topics, "learning": lvd | {"learning": data.fmt_dur(lvd["learning_sec"]), "doing": data.fmt_dur(lvd["doing_sec"])},
             "streak": learner.streak(con, d), "skills": extract.skill_map(con, d),
             "sources": sorted({x["source"] for x in topics if x["kind"] == "web" and x["source"]})}
        lt = learner.topics_for_llm(topics)
        inp = base | {"topics": lt, "learning": {k: f["learning"][k] for k in ("learning", "doing", "learning_pct")}, "streak_days": f["streak"]["days"]} if lt else None

        def finish(w):
            by = {c["topic_id"]: c for c in w["cards"]}
            tops = [x | ({k: by[x["topic_id"]][k] for k in ("til", "question", "answer")} if x["topic_id"] in by else {}) for x in topics]
            return {k: v for k, v in f.items() if k != "topics"} | {"topics": tops}

        return Plan(f, inp, lambda: learner.template(lt, d, lang), finish)
    if mode == "balance":
        f = balance.build(con, cfg, d)
        inp = balance.llm_input(f, base) if f["rules"] else None
        return Plan(f, inp, lambda: balance.template(f, lang, soften), lambda w: f | w)
    raise ModeError(f"mode must be one of {', '.join(MODES)}")


def _localize_in_place(v, lang: str) -> None:
    """Durations inside the page's facts -> the short form of `lang`, in place (the
    plan's template and finish closures hold these same objects)."""
    if lang == "en":
        return
    items = v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else []
    for k, x in list(items):
        if isinstance(x, (dict, list)):
            _localize_in_place(x, lang)
        elif isinstance(x, str):
            v[k] = common.localize(x, lang, "short")


def _check(mode: str):
    return {"data": data.check, "portfolio": portfolio.check, "learner": learner.check, "balance": balance.check}[mode]


def overlay(home: Path, doc: dict) -> dict:
    """The owner's live decisions on top of a cached page."""
    d = date.fromisoformat(doc["story_date"])
    if doc.get("mode") == "portfolio":
        portfolio.overlay(doc, home)
    elif doc.get("mode") == "learner":
        learner.overlay(doc, home, d)
    return doc


def build_mode(home: Path, d: date, mode: str, voice: str | None = None, force: bool = False, log=print, con=None) -> dict:
    """Build (or return the cached) page of one mode for day D."""
    if mode not in MODES:
        raise ModeError(f"mode must be one of {', '.join(MODES)}")
    paths = Paths(home)
    cfg = Config.load(home)
    if mode == "balance" and not mode_settings(cfg)["show_balance"]:
        raise ModeError("the Balance mode is turned off in Settings")
    own = con is None
    con = con or db.connect(paths.db)
    try:
        if not con.execute("SELECT count(*) FROM gold_daily_metrics WHERE story_date = ?", [d]).fetchone()[0]:
            raise ModeError(f"no data for {d}: build the day first")
        from ..narrator.engine import EpisodeError, resolve_voice  # noqa: PLC0415

        try:  # the day's voice: a built-in voice or the owner's storyteller (soul), and its story language
            voice, soul, lang = resolve_voice(home, cfg, voice_of_day(home, cfg, d, voice))
        except EpisodeError:
            voice, soul, lang = resolve_voice(home, cfg, None)
        scrub = Scrubber(cfg.internal_hostnames).scrub_text
        notes_today, soften = notes_of_day(con, cfg, d)
        soften = soften and voice == "roast"
        base = _base(cfg, d, mode, voice, lang, soften, notes_today, soul)
        plan = _plan(con, home, cfg, d, mode, base, lang, soften)
        # what the storyteller reads: durations in the story language's long form ("4 jam 40 menit")
        llm_inp = common.localize(plan.inp, lang, "long") if plan.inp is not None else None
        # what the page shows (and the built-in words use): the short form ("4 j 40 m")
        _localize_in_place(plan.facts, lang)
        pv = common.system_prompt(mode, voice, soften, lang, soul, scrub)[1]
        from .. import souls as soulmod  # noqa: PLC0415

        h = _ihash({"facts": plan.facts, "inp": llm_inp, "soul": soulmod.soul_hash(soul) if soul is not None else None}, pv)
        cache = mode_file(home, d, mode)
        old = read_json(cache, None)
        if old and not force and old.get("input_hash") == h:
            log(f"{mode} page for {d} is up to date")
            return overlay(home, old) | {"action": "unchanged"}
        if plan.inp is None:
            w = common.Words(None, "template", [], "nothing for the storyteller to write", None, "template", pv, 0)
        else:
            w = common.write_words(paths, cfg, d, mode, llm_inp, SCHEMAS[mode], _check(mode), log, soul, scrub)
        body = plan.finish(w.words or plan.template())
        no, title = _story_row(con, d)
        from ..narrator.engine import date_label  # noqa: PLC0415

        wd, dl = date_label(d, lang)
        doc = {
            "schema": "pipestory.mode/1", "story_date": d.isoformat(), "mode": mode, "episode_no": no, "title": title,
            "date_label": f"{wd}, {dl}", "voice": voice, "language": lang, "softened": soften,
            "soul": {"slug": soul.slug, "name": soul.name} if soul is not None else None,
            "validation_status": w.status, "validation_notes": w.notes, "fallback_reason": w.fallback_reason,
            "provider": w.provider, "model": w.model if w.words else "template", "prompt_version": pv, "input_hash": h,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "notes_used": len(notes_today), "secrets_sent": 0,
        } | body
        if mode == "learner":
            cards = [{k: x.get(k) for k in ("topic_id", "topic", "question", "answer", "kind", "source", "skills")}
                     for x in doc["topics"] if x.get("question")]
            learner.add_cards(home, d, cards)
        atomic_json(cache, doc)
        _write_gold(con, doc)
        if mode == "portfolio":
            portfolio.sync_gold(con, home)
        log(f"{mode} page for {d} [{w.status}] -> {cache}")
        return overlay(home, doc) | {"action": "generated"}
    finally:
        if own:
            con.close()


def _write_gold(con, doc: dict) -> None:
    d = date.fromisoformat(doc["story_date"])
    con.execute("BEGIN")
    con.execute("DELETE FROM gold_episodes WHERE story_date = ? AND mode = ?", [d, doc["mode"]])
    con.execute(
        "INSERT INTO gold_episodes (story_date, mode, episode_no, title, voice, episode_json, episode_markdown, validation_status, validation_notes, "
        "provider, model, prompt_version, input_hash, markdown_path, generated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [d, doc["mode"], doc.get("episode_no"), doc.get("title"), doc["voice"], json.dumps(doc, ensure_ascii=False), markdown(doc),
         doc["validation_status"], json.dumps(doc["validation_notes"]), doc["provider"], doc["model"], doc["prompt_version"], doc["input_hash"], None, now_utc()],
    )
    con.execute("COMMIT")


def mark_stale(home: Path, d: date) -> int:
    """After D was rebuilt: its cached pages, and those of later days (their baselines,
    streaks and skill maps include D), are checked again on the next open (rebuilt
    only if their input really changed)."""
    n = 0
    folder = Paths(home).episodes / "modes"
    for p in sorted(folder.glob("????-??-??.*.json")) if folder.exists() else []:
        if p.name[:10] < d.isoformat() or p.name.split(".")[1] not in MODES:
            continue
        doc = read_json(p, None)
        if doc and not doc.get("stale"):
            doc["stale"] = True
            atomic_json(p, doc)
            n += 1
    return n


def peek(home: Path, d: date, mode: str) -> dict | None:
    """The cached page when it is current (what show() would return without building), else None.
    Reads files only, so the app can call it without waiting for a running build."""
    if mode == "story":
        return read_json(Paths(home).episodes / f"{d.isoformat()}.json", None)
    cached = read_json(mode_file(home, d, mode), None)
    story_voice = (read_json(Paths(home).episodes / f"{d.isoformat()}.json", {}) or {}).get("voice")
    if cached and not cached.get("stale") and (not story_voice or cached.get("voice") == story_voice):
        return overlay(home, cached) | {"action": "cached"}
    return None


def show(home: Path, d: date, mode: str, log=print) -> dict:
    """The cached page with the owner's decisions laid over it; built on first
    open, checked again when the day was rebuilt or the story changed voice."""
    if mode == "story":
        doc = read_json(Paths(home).episodes / f"{d.isoformat()}.json", None)
        if not doc:
            raise ModeError(f"no episode for {d}")
        return doc
    hit = peek(home, d, mode)
    if hit:
        return hit
    doc = build_mode(home, d, mode, log=log)
    if doc.get("action") == "unchanged" and doc.get("stale"):
        doc.pop("stale", None)
        atomic_json(mode_file(home, d, mode), {k: v for k, v in doc.items() if k != "action"})
    return doc


def refresh_file(home: Path, d: date, mode: str) -> None:
    """Write the overlay into the cached file too, so the phone (read-only) sees decisions."""
    p = mode_file(home, d, mode)
    doc = read_json(p, None)
    if doc:
        doc = overlay(home, doc)
        doc.pop("action", None)
        atomic_json(p, doc)


def markdown(doc: dict) -> str:
    """A plain Markdown rendering of a mode page (stored with the gold row, used by the export)."""
    m, lines = doc["mode"], [f"## {doc['mode'].capitalize()} · {doc.get('date_label', doc['story_date'])}", ""]
    if m == "data":
        lines += [f"> {doc.get('commentary', '')}", "", "| metric | today | 7-day avg | 30-day avg | |", "|---|---|---|---|---|"]
        for x in doc.get("metrics", []):
            a = x.get("anomaly") or {}
            lines.append(f"| {x['label']} | {x['today'] or '–'} | {x['avg_7d'] or '–'} | {x['avg_30d'] or '–'} | {a.get('direction', '')} |")
    elif m == "portfolio":
        for e in doc.get("entries", []):
            lines.append(f"- **{e['title']}**: {e['summary']}" + (f" _({', '.join(e.get('skills', []))})_" if e.get("skills") else ""))
    elif m == "learner":
        lv = doc.get("learning", {})
        lines += [f"Learning {lv.get('learning')} · doing {lv.get('doing')} · streak {doc.get('streak', {}).get('days', 0)} day(s)", ""]
        for x in doc.get("topics", []):
            lines.append(f"- **{x['topic']}** ({x['source']}): {x.get('til', '')}")
    elif m == "balance":
        lines += [doc.get("reflection", ""), ""] + [f"- {s['text']}" for s in doc.get("suggestions", [])]
    return "\n".join(lines) + "\n"


def fake_words(inp: dict) -> dict:
    """The fake storyteller's answer for a mode (tests, CI, simulated days)."""
    from .. import moments  # noqa: PLC0415

    return {"data": data.fake, "portfolio": portfolio.fake, "learner": learner.fake, "balance": balance.fake,
            "portfolio-rollup": portfolio.fake_rollup, "moments": moments.fake, "meme": moments.fake_meme}[inp["mode"]](inp)


__all__ = ["ALL_MODES", "MODES", "ModeError", "build_mode", "show", "peek", "mark_stale", "mode_settings", "voice_of_day", "available", "overlay", "refresh_file", "fake_words", "language"]
