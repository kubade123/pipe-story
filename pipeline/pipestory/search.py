"""Search over every episode (0.17): title, story text, apps, the owner's photo
captions and note texts / voice-note transcripts.

Everything is read from the files the pipeline already wrote (episode JSON, notes,
photo manifests), loaded into a small in-memory DuckDB table and matched there (all
words must appear, case-insensitive). No index to keep in step, no writer lock on
the database file, nothing leaves the PC. The DuckDB FTS extension is not used: it
has to be downloaded at run time, and a few thousand short texts do not need it.

One result per day: the best match, a snippet around it, and which parts matched."""

from __future__ import annotations

import json
import re
from pathlib import Path

import duckdb

from . import lookback, myphotos, notes
from .config import Paths

WEIGHT = {"title": 5, "caption": 4, "app": 3, "note": 3, "story": 1}
KINDS = tuple(WEIGHT)
MAX_QUERY = 200


def terms(q: str) -> list[str]:
    return [w for w in re.split(r"\s+", (q or "").strip().casefold()[:MAX_QUERY]) if w][:8]


def _docs(home: Path) -> list[tuple[str, str, str]]:
    """(story_date, kind, text) for everything searchable."""
    rows: list[tuple[str, str, str]] = []
    for e in lookback.episodes(home):
        d = e["story_date"]
        rows.append((d, "title", " — ".join(x for x in (e.get("title"), e.get("dek")) if x)))
        nt = e.get("next_time")
        nt = [nt.get("heading"), nt.get("body")] if isinstance(nt, dict) else [nt]
        story = [e.get("hook"), e.get("previously_on"), *nt]
        for a in e.get("acts", []):
            story += [a.get("heading"), *(a.get("paragraphs") or [])]
        rows.append((d, "story", "\n".join(x for x in story if isinstance(x, str) and x)))
        apps = [a.get("name") for a in e.get("top_apps", [])] + [c.get("name") for c in e.get("cast", []) if str(c.get("cast_id", "")).startswith(("app:", "domain:"))]
        rows.append((d, "app", ", ".join(x for x in dict.fromkeys(apps) if x)))
    root = home / "media"
    for day in sorted(p.name for p in root.glob("????-??-??") if p.is_dir()) if root.exists() else []:
        for p in myphotos.load(home, day)["photos"]:
            if (p.get("caption") or "").strip():
                rows.append((day, "caption", p["caption"].strip()))
        for n in notes.scan(home, day):
            if n.get("problems"):
                continue
            text = (n.get("text") if n.get("kind") == "text" else (n.get("transcript") or {}).get("text")) or ""
            if text.strip():
                rows.append((day, "note", text.strip()))
    return [r for r in rows if r[2]]


def snippet(text: str, words: list[str], width: int = 150) -> str:
    flat = " ".join(text.split())
    low = flat.casefold()
    at = min((i for i in (low.find(w) for w in words) if i >= 0), default=0)
    start = max(0, at - width // 3)
    if start:
        start = flat.rfind(" ", 0, start) + 1 or start
    end = min(len(flat), start + width)
    if end < len(flat):
        end = flat.rfind(" ", start, end) if flat.rfind(" ", start, end) > at else end
    return ("… " if start else "") + flat[start:end].strip() + (" …" if end < len(flat) else "")


def search(home: Path, query: str, limit: int = 30) -> dict:
    words = terms(query)
    if not words:
        return {"query": query, "results": []}
    docs = _docs(home)
    con = duckdb.connect(":memory:")
    try:
        con.execute("CREATE TABLE doc (d VARCHAR, kind VARCHAR, body VARCHAR, low VARCHAR)")
        con.executemany("INSERT INTO doc VALUES (?, ?, ?, ?)", [(d, k, t, t.casefold()) for d, k, t in docs])
        cond = " AND ".join("strpos(low, ?) > 0" for _ in words)
        hits = con.execute(f"SELECT d, kind, body FROM doc WHERE {cond}", words).fetchall()  # noqa: S608 - only placeholders
    finally:
        con.close()
    by_day: dict[str, list[tuple[str, str]]] = {}
    for d, k, body in hits:
        by_day.setdefault(d, []).append((k, body))
    briefs = {e["story_date"]: lookback.brief(e) for e in lookback.episodes(home)}
    out = []
    for d, hs in by_day.items():
        hs.sort(key=lambda h: -WEIGHT[h[0]])
        kind, body = hs[0]
        out.append(
            {"date": d, "episode_no": (briefs.get(d) or {}).get("episode_no"), "title": (briefs.get(d) or {}).get("title"), "kind": kind,
             "kinds": [k for k, _ in hs], "snippet": snippet(body, words), "score": sum(WEIGHT[k] for k, _ in hs)}
        )
    out.sort(key=lambda r: r["date"], reverse=True)
    out.sort(key=lambda r: -r["score"])
    return {"query": query, "results": out[: max(1, min(limit, 100))], "total": len(out)}
