"""Google Calendar, read-only (docs/CALENDAR.md). Off unless `[calendar] on = true`.

The app fetches into `calendar/events.json` in the data folder (app/src-tauri/src/sync/
calendar.rs); declined and cancelled events never get there, attendees are a number.
Steps: `ingest` -> `bronze_calendar_events`; `build` -> `silver_calendar_events` (clipped
to the story day, titles scrubbed); `gold` -> the `calendar` block of gold_daily_metrics;
`for_input` -> the narrator's receipts. Event titles never go into posters, memes or reels."""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import pause
from .config import Config
from .db import insert_rows
from .ingest import StepResult, now_utc
from .patterns import title_matches
from .scrub import Scrubber
from .story import fmt_dur

FILE = Path("calendar") / "events.json"
MIN_GAP = timedelta(minutes=60)  # a shorter break between events is not worth telling
MAX_EVENTS = 20
R_LINK = re.compile(r"(?i)\b(?:https?://|www\.|meet\.google\.com/|zoom\.us/)\S+")
R_CODE = re.compile(r"\b[a-z]{3}-[a-z]{4}-[a-z]{3}\b|\b\d[\d -]{7,}\d\b")


def settings(cfg: Config | None) -> dict:
    """`[calendar]` with defaults."""
    c = (cfg.calendar if cfg else None) or {}
    return {"on": bool(c.get("on", False)), "location": bool(c.get("location", False))}


def clean(text: str, scrubber: Scrubber) -> str:
    """An event title or place: links and meeting codes out, then the usual scrubber."""
    text = R_CODE.sub("[code]", R_LINK.sub("[link]", " ".join((text or "").split())))
    return (scrubber.scrub_text(text) or "")[:120]


def _ms(v) -> datetime:
    return datetime.fromtimestamp(int(v) / 1000.0, tz=timezone.utc).replace(tzinfo=None)


def read_cache(home: Path) -> dict:
    try:
        doc = json.loads((home / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def read_items(doc: dict, cfg: Config, d: date) -> tuple[list[dict], int]:
    """Events touching story day d, the same one from two calendars once. -> (items, malformed)."""
    start, end = cfg.clock.bounds(d)
    by_key: dict[tuple, dict] = {}
    bad = 0
    for cal in (doc.get("calendars") or {}).values():
        for eid, e in (cal.get("events") or {}).items():
            try:
                if e.get("all_day"):
                    # the end date is the day after the last one
                    if not date.fromisoformat(e["start_date"]) <= d < date.fromisoformat(e["end_date"]):
                        continue
                    s, t = start, end
                else:
                    s, t = _ms(e["start_ms"]), _ms(e["end_ms"])
                    if t <= start or s >= end or t <= s:
                        continue
                x = {"id": str(eid), "start": s, "end": t, "all_day": bool(e.get("all_day")), "title": str(e.get("title") or ""),
                     "location": str(e.get("location") or ""), "attendees": int(e.get("attendees") or 0), "type": str(e.get("type") or "default")}
            except (KeyError, TypeError, ValueError, AttributeError, OSError, OverflowError):
                bad += 1
                continue
            by_key.setdefault((x["start"], x["end"], x["title"]), x)
    return sorted(by_key.values(), key=lambda x: (x["start"], x["end"], x["title"])), bad


def ingest(con, cfg: Config, home: Path, d: date) -> StepResult:
    """Events of story day d from the app's cache. Off: everything fetched before goes.
    Events in a PC pause and titles on the never-recorded list are dropped."""
    on = settings(cfg)
    if not on["on"]:
        con.execute("DELETE FROM bronze_calendar_events")
        con.execute("DELETE FROM silver_calendar_events")
        return StepResult(0, 0, "calendar off ([calendar] on = false)")
    doc = read_cache(home)
    if doc.get("from_ms") and cfg.clock.bounds(d)[1] <= _ms(doc["from_ms"]):
        return StepResult(0, 0, "older than what the app fetches: kept as it was", "skipped")
    items, bad = read_items(doc, cfg, d)
    wins = pause.windows(home, "pc")
    kept = [
        x for x in items
        if (x["all_day"] or pause.clip(x["start"], x["end"], wins) == [(x["start"], x["end"])])
        and not title_matches(cfg.denylist_title_patterns, x["title"])
    ]
    ts = now_utc()
    con.execute("BEGIN")
    con.execute("DELETE FROM bronze_calendar_events WHERE story_date = ?", [d])
    if kept:
        insert_rows(con, "bronze_calendar_events", [
            (d, x["id"], x["start"], x["end"], x["all_day"], x["title"], x["location"] if on["location"] else "", x["attendees"], x["type"], ts)
            for x in kept
        ])
    con.execute("COMMIT")
    return StepResult(len(items) + bad, len(kept), f"malformed={bad} dropped={len(items) - len(kept)}")


def _kind(etype: str, attendees: int) -> str:
    if etype == "outOfOffice":
        return "away"
    return "meeting" if attendees >= 2 and etype != "focusTime" else "block"


def build(con, cfg: Config, scrubber: Scrubber, d: date) -> StepResult:
    """bronze -> silver: clipped to the story day, titles and places scrubbed."""
    start, end = cfg.clock.bounds(d)
    rows = con.execute(
        "SELECT start_utc, end_utc, all_day, title, location, attendees, type FROM bronze_calendar_events WHERE story_date = ? ORDER BY start_utc, end_utc",
        [d],
    ).fetchall()
    out = [(d, max(s, start), min(e, end), a, clean(t, scrubber), clean(loc, scrubber), n, _kind(k, n)) for s, e, a, t, loc, n, k in rows]
    con.execute("BEGIN")
    con.execute("DELETE FROM silver_calendar_events WHERE story_date = ?", [d])
    if out:
        insert_rows(con, "silver_calendar_events", out)
    con.execute("COMMIT")
    return StepResult(len(rows), len(out), "")


def _union(spans: list[tuple]) -> list[list]:
    out: list[list] = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def _total(spans: list[tuple]) -> int:
    return int(sum((e - s).total_seconds() for s, e in _union(spans)))


def gold(con, cfg: Config, d: date, window=None, now: datetime | None = None) -> dict | None:
    """The `calendar` block of gold_daily_metrics: only events that have started (within a
    part's `window`). None when there is nothing."""
    if not settings(cfg)["on"]:
        return None
    start, end = cfg.clock.bounds(d)
    lo, hi = (window.start, window.end) if window else (start, end)
    hi = min(hi, now or now_utc())
    rows = con.execute(
        "SELECT start_utc, end_utc, all_day, title, location, attendees, kind FROM silver_calendar_events WHERE story_date = ? ORDER BY start_utc, end_utc",
        [d],
    ).fetchall()
    hm = lambda t: cfg.clock.tz.to_local(t).strftime("%H:%M")  # noqa: E731
    timed = [r for r in rows if not r[2] and lo <= r[0] < hi]
    events = []
    for s, e, _, title, loc, n, kind in timed[:MAX_EVENTS]:
        x = {"start": hm(s), "end": hm(e), "duration_sec": int((e - s).total_seconds()), "kind": kind}
        if title:
            x["title"] = title
        if loc:
            x["location"] = loc
        if n >= 2:
            x["people"] = int(n)
        events.append(x)
    out: dict = {}
    if events:
        out["events"] = events
        for kind, key in (("meeting", "meeting"), ("block", "block")):
            spans = [(r[0], r[1]) for r in timed if r[6] == kind]
            if spans:
                out[f"{key}s"], out[f"{key}_sec"] = len(spans), _total(spans)
        busy = _union([(r[0], r[1]) for r in timed])
        out["gaps"] = [
            {"from": hm(a[1]), "to": hm(b[0]), "duration_sec": int((b[0] - a[1]).total_seconds())}
            for a, b in zip(busy, busy[1:]) if b[0] - a[1] >= MIN_GAP
        ]
    days = [r[3] for r in rows if r[2] and r[3]] if lo < hi else []
    if days:
        out["all_day"] = days[:5]
    return out or None


def for_input(block: dict | None) -> dict | None:
    """The gold block as the narrator reads it."""
    if not block:
        return None
    out: dict = {}
    if block.get("events"):
        out["events"] = [{k: v for k, v in e.items() if k != "duration_sec"} | {"length": fmt_dur(e["duration_sec"])} for e in block["events"]]
    for key in ("meeting", "block"):
        if block.get(f"{key}s"):
            out[f"{key}s"] = block[f"{key}s"]
            out[f"{key}_time"] = fmt_dur(block[f"{key}_sec"])
    if block.get("gaps"):
        out["free_gaps"] = [{"from": g["from"], "to": g["to"], "length": fmt_dur(g["duration_sec"])} for g in block["gaps"]]
    if block.get("all_day"):
        out["all_day"] = block["all_day"]
    return out


def titles(inp: dict) -> list[str]:
    """Every event title and place in the narrator input."""
    c = inp.get("calendar") or {}
    out = [e.get(k) for e in c.get("events") or [] for k in ("title", "location")] + list(c.get("all_day") or [])
    return [x for x in out if x]


def shared_text_errors(ep: dict, inp: dict) -> list[str]:
    """The title and the tagline go onto posters and reels: no event title or place there."""
    errs = []
    for key in ("title", "tagline"):
        text = (ep.get(key) or "").casefold()
        if any(len(x) >= 3 and re.search(rf"(?<!\w){re.escape(x.casefold())}(?!\w)", text) for x in titles(inp)):
            errs.append(f"{key}: it is shown on posters and reels, so it must not name a calendar event or place (INPUT.calendar); write another one")
    return errs
