"""Portfolio mode: accomplishments of the day, for the owner to confirm.

Candidates are found deterministically (silver_work_items, beats, notes):
  project   a project with >= 30 min active (files, skills, pushes/tests)
  new_file  a file never seen before, >= 20 min, not the one the project's day opened with
  shipped   a push/deploy on a project with 10-30 min (above 30 min it is a
            signal on the project candidate)
  note      a sentence in a note that says something was finished
The storyteller words each candidate (title + one sentence), fact-checked; else
templates. NOTHING enters the portfolio until the owner confirms it: decisions
(confirmed with optional edits, rejected) live in `portfolio.json` in the data
folder, and `gold_portfolio_entries` is rebuilt from the confirmed ones.

Roll-ups (week / month) turn confirmed entries into résumé bullets and a
LinkedIn post draft (copied by the owner; PipeStory never posts anything)."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from ..config import Config, Paths
from ..story import fmt_dur
from .common import atomic_json, id_errors, now_iso, read_json, t, text_errors
from .extract import hid, load_work_items, skills_for

MIN_PROJECT_SEC = 30 * 60
MIN_NEW_FILE_SEC = 20 * 60
MIN_SHIPPED_SEC = 10 * 60
R_DONE = re.compile(
    r"\b(fixed|shipped|built|solved|finished|deployed|merged|released|implemented|launched|completed|wrote|refactored|migrated|"
    r"memperbaiki|selesai|menyelesaikan|berhasil|merilis|membuat|membangun)\b", re.I)
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["entries"],
    "properties": {"entries": {"type": "array", "maxItems": 12, "items": {
        "type": "object", "additionalProperties": False, "required": ["candidate_id", "title", "summary"],
        "properties": {"candidate_id": {"type": "string"}, "title": {"type": "string", "minLength": 3, "maxLength": 90},
                       "summary": {"type": "string", "minLength": 8, "maxLength": 260}}}}},
}
ROLLUP_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["bullets", "linkedin"],
    "properties": {"bullets": {"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "string", "minLength": 8, "maxLength": 200}},
                   "linkedin": {"type": "string", "minLength": 40, "maxLength": 1500}},
}


def cid(d: date, kind: str, key: str) -> str:
    return "pf-" + hid(d.isoformat(), kind, key.lower())


def candidates(con, d: date, notes_today: list[dict]) -> list[dict]:
    items = load_work_items(con, d)
    projects = [x for x in items if x["kind"] == "project"]
    out = []
    for p in projects:
        sig = (p["signals"] or {}).get("signals", [])
        files = (p["signals"] or {}).get("files", [])
        if p["active_sec"] >= MIN_PROJECT_SEC:
            out.append({"candidate_id": cid(d, "project", p["name"]), "kind": "project", "project": p["name"], "files": files[:5],
                        "time": fmt_dur(p["active_sec"]), "from": p["first"], "to": p["last"], "skills": p["skills"],
                        "signals": sorted({s["type"] for s in sig}), "source": "screen"})
        elif p["active_sec"] >= MIN_SHIPPED_SEC and any(s["type"] in ("push", "deploy") for s in sig):
            first = next(s for s in sig if s["type"] in ("push", "deploy"))
            out.append({"candidate_id": cid(d, "shipped", p["name"]), "kind": "shipped", "project": p["name"], "files": files[:5],
                        "time": fmt_dur(p["active_sec"]), "at": first["time"], "skills": p["skills"], "signals": sorted({s["type"] for s in sig}),
                        "source": "screen"})
    opened = {p["name"]: p["first"] for p in projects}
    for f in (x for x in items if x["kind"] == "file"):
        # like the breakthrough beat: the file that opens a project's day was not started today, just new to PipeStory
        if f["is_new"] and f["active_sec"] >= MIN_NEW_FILE_SEC and opened.get(f["project"]) != f["first"]:
            out.append({"candidate_id": cid(d, "new_file", f["name"]), "kind": "new_file", "file": f["name"], "project": f["project"],
                        "time": fmt_dur(f["active_sec"]), "from": f["first"], "skills": f["skills"], "source": "screen"})
    from ..notes import sentences  # noqa: PLC0415

    for n in notes_today:
        for s in sentences(n.get("text") or ""):
            if R_DONE.search(s) and 12 <= len(s) <= 300 and not re.search(r"\b(tomorrow|besok|will|akan)\b", s, re.I):
                out.append({"candidate_id": cid(d, "note", s), "kind": "note", "text": s.strip()[:220], "at": n.get("time"),
                            "skills": skills_for(s), "source": "note"})
    return out[:12]


def llm_input(cands: list[dict], base: dict, ctx: dict) -> dict:
    return base | {"candidates": cands} | ctx


def check(words: dict, inp: dict) -> list[str]:
    ids = {c["candidate_id"] for c in inp["candidates"]}
    errs = id_errors(words.get("entries", []), "candidate_id", ids, "entries") + text_errors(words, inp)
    missing = ids - {e.get("candidate_id") for e in words.get("entries", [])}
    if missing:
        errs.append(f"entries: every candidate needs an entry; missing {sorted(missing)}")
    return errs


def template_entry(c: dict, lang: str) -> dict:
    if c["kind"] == "project":
        files = t("p.files", lang, files=", ".join(c["files"][:3])) if c.get("files") else ""
        return {"title": t("p.project", lang, project=c["project"]), "summary": t("p.project_sum", lang, time=c["time"], project=c["project"], files=files)}
    if c["kind"] == "new_file":
        s = t("p.new_file_sum", lang, project=c["project"], time=c["time"], file=c["file"]) if c.get("project") else \
            t("p.new_file_sum_np", lang, time=c["time"], file=c["file"])
        return {"title": t("p.new_file", lang, file=c["file"]), "summary": s}
    if c["kind"] == "shipped":
        return {"title": t("p.shipped", lang, project=c["project"]), "summary": t("p.shipped_sum", lang, project=c["project"], time=c["at"])}
    return {"title": t("p.note", lang), "summary": c["text"]}


def template(cands: list[dict], lang: str) -> dict:
    return {"entries": [{"candidate_id": c["candidate_id"]} | template_entry(c, lang) for c in cands]}


def fake(inp: dict) -> dict:
    return {"entries": [{"candidate_id": c["candidate_id"], "title": "Worked on " + (c.get("project") or c.get("file") or "a note"),
                         "summary": "Written by the fake test storyteller from the candidate."} for c in inp["candidates"]]}


# -------------------------------------------------------------- decisions ---


def store_path(home: Path) -> Path:
    return home / "portfolio.json"


def load_store(home: Path) -> dict:
    s = read_json(store_path(home), {})
    return {"schema": "pipestory.portfolio/1", "decisions": dict(s.get("decisions") or {})}


def decide(home: Path, d: date, entry_id: str, action: str, title: str | None = None, summary: str | None = None,
           skills: list[str] | None = None, candidate: dict | None = None) -> dict:
    """confirm (optionally edited) | reject | undo. The candidate's facts are kept with the entry."""
    if action not in ("confirm", "reject", "undo"):
        raise ValueError("action must be confirm, reject or undo")
    st = load_store(home)
    if action == "undo":
        st["decisions"].pop(entry_id, None)
    else:
        c = candidate or {}
        old = st["decisions"].get(entry_id, {})
        new_title = (title if title is not None else old.get("title") or c.get("title") or "").strip()[:120]
        new_summary = (summary if summary is not None else old.get("summary") or c.get("summary") or "").strip()[:400]
        if action == "confirm" and not new_title:
            raise ValueError("an entry needs a title")
        edited = bool(old.get("edited")) or (title is not None and title.strip() != (c.get("title") or "").strip()) or \
            (summary is not None and summary.strip() != (c.get("summary") or "").strip())
        st["decisions"][entry_id] = {
            "entry_id": entry_id, "date": d.isoformat(), "status": "confirmed" if action == "confirm" else "rejected",
            "kind": c.get("kind") or old.get("kind"), "title": new_title, "summary": new_summary,
            "skills": [s.strip()[:40] for s in (skills if skills is not None else old.get("skills") or c.get("skills") or []) if s and s.strip()][:10],
            "evidence": {k: c[k] for k in ("project", "file", "files", "time", "from", "to", "at", "signals", "source") if k in c} or old.get("evidence", {}),
            "edited": edited, "decided_at": now_iso(),
        }
    atomic_json(store_path(home), st)
    return st["decisions"].get(entry_id) or {"entry_id": entry_id, "status": "pending"}


def sync_gold(con, home: Path) -> int:
    rows = [(e["entry_id"], date.fromisoformat(e["date"]), e.get("kind"), e["title"], e.get("summary"), json.dumps(e.get("skills", [])),
             json.dumps(e.get("evidence", {})), bool(e.get("edited")), datetime.strptime(e["decided_at"], "%Y-%m-%dT%H:%M:%SZ"))
            for e in load_store(home)["decisions"].values() if e["status"] == "confirmed"]
    con.execute("BEGIN")
    con.execute("DELETE FROM gold_portfolio_entries")
    if rows:
        con.executemany("INSERT INTO gold_portfolio_entries VALUES (?,?,?,?,?,?,?,?,?)", rows)
    con.execute("COMMIT")
    return len(rows)


def overlay(doc: dict, home: Path) -> dict:
    """The owner's decisions on top of the cached candidates."""
    dec = load_store(home)["decisions"]
    for e in doc.get("entries", []):
        x = dec.get(e["candidate_id"])
        e["status"] = x["status"] if x else "pending"
        if x and x["status"] == "confirmed":
            e["confirmed"] = {k: x[k] for k in ("title", "summary", "skills", "edited", "decided_at")}
    doc["counts"] = {s: sum(1 for e in doc.get("entries", []) if e["status"] == s) for s in ("pending", "confirmed", "rejected")}
    return doc


def confirmed(home: Path, d1: date | None = None, d2: date | None = None) -> list[dict]:
    out = [e for e in load_store(home)["decisions"].values() if e["status"] == "confirmed"
           and (d1 is None or d1.isoformat() <= e["date"]) and (d2 is None or e["date"] <= d2.isoformat())]
    return sorted(out, key=lambda e: (e["date"], e["entry_id"]))


# ----------------------------------------------------------------- roll-up ---


def _join(xs: list[str], lang: str) -> str:
    xs = [x for x in xs if x]
    if len(xs) <= 1:
        return "".join(xs)
    return ", ".join(xs[:-1]) + f" {t('p.and', lang)} " + xs[-1]


def rollup_template(entries: list[dict], kind: str, lang: str) -> dict:
    skills = []
    for e in entries:
        for s in e.get("skills", []):
            if s not in skills:
                skills.append(s)
    bullets = [t("p.bullet", lang, title=e["title"], skills=", ".join(e["skills"][:3])) if e.get("skills") else e["title"] for e in entries[:6]]
    items = _join([e["title"][0].lower() + e["title"][1:] for e in entries[:4]], lang)
    period = t(f"p.{kind}", lang)
    return {"bullets": bullets, "linkedin": t("p.linkedin", lang, period=period, items=items, skills=", ".join(skills[:5]) or "-")}


def rollup(home: Path, cfg: Config, kind: str, key: str, voice: str, lang: str, force: bool = False, log=print) -> dict:
    """Résumé bullets and a LinkedIn draft from the CONFIRMED entries of a week or month (cached)."""
    from ..lookback import period_dates  # noqa: PLC0415
    from . import common  # noqa: PLC0415

    if kind not in ("week", "month"):
        raise ValueError("a roll-up is for a week or a month")
    from ..narrator.engine import EpisodeError, resolve_voice  # noqa: PLC0415
    from ..scrub import Scrubber  # noqa: PLC0415

    try:  # a custom storyteller (soul) words the roll-up too, in its own language
        voice, soul, lang = resolve_voice(home, cfg, voice)
    except EpisodeError:
        soul = None
    first, last, label = period_dates(kind, key)
    entries = confirmed(home, first, last)
    facts = [{k: e.get(k) for k in ("date", "title", "summary", "skills")} | {"evidence": e.get("evidence", {})} for e in entries]
    from .. import souls as soulmod  # noqa: PLC0415

    h = hashlib.sha256(json.dumps([facts, voice, lang, soulmod.soul_hash(soul) if soul is not None else None], sort_keys=True).encode()).hexdigest()[:16]
    cache = home / "portfolio" / f"rollup-{kind}-{key}.json"
    old = read_json(cache, None)
    if old and not force and old.get("input_hash") == h:
        return old
    doc = {"schema": "pipestory.portfolio-rollup/1", "kind": kind, "key": key, "label": label, "from": first.isoformat(), "to": last.isoformat(),
           "entries": facts, "count": len(facts), "input_hash": h, "generated_at": now_iso(), "voice": voice, "language": lang}
    if not entries:
        doc |= {"bullets": [], "linkedin": "", "writer": "template", "validation_status": "template"}
    else:
        inp = {"mode": "portfolio-rollup", "voice": voice, "language": lang, "period": label, "entries": facts}
        w = common.write_words(Paths(home), cfg, first, "portfolio-rollup", common.localize(inp, lang, "long"), ROLLUP_SCHEMA,
                               lambda w_, i: text_errors(w_, i), log, soul, Scrubber(cfg.internal_hostnames).scrub_text)
        words = w.words or rollup_template(entries, kind, lang)
        doc |= words | {"writer": f"{w.provider}:{w.model}" if w.words else "template", "validation_status": w.status,
                        "prompt_version": w.prompt_version, "fallback_reason": w.fallback_reason}
    atomic_json(cache, doc)
    return doc


def fake_rollup(inp: dict) -> dict:
    return {"bullets": [e["title"] for e in inp["entries"][:6]], "linkedin": "A fake storyteller draft about this period's confirmed work, for tests only."}


def period_keys(d: date) -> dict:
    y, w, _ = d.isocalendar()
    return {"week": f"{y}-W{w:02d}", "month": d.strftime("%Y-%m")}


__all__ = ["timedelta"]
