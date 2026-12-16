"""Sleep and steps from the phone's Health Connect (docs/ANDROID_COMPANION.md §8).

Off unless `[health] phone = true`. The PC sync service writes what the phone uploads to
`inbox/android/<device_id>/health-<UTC date of start>.jsonl`, one object per line:

    {"v": 1, "type": "sleep"|"steps", "id": "<sha1>", "device_id": "android-<16 hex>",
     "start_ms": ..., "end_ms": ..., "count": 812 (steps only), "batch_id": "...", "received_ms": ...}

A steps line is one clock hour. The phone sends an id again when its value changes (the
current hour grows, a watch syncs late), so the latest `received_ms` of an id wins.
Steps: `ingest` -> `bronze_health`; `build` -> `silver_health` (the same night or hour
from two phones counted once); `gold` -> the `health` block of gold_daily_metrics;
`for_input` -> the narrator's receipts. These numbers never go into posters, memes or reels."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path

from . import pause
from .config import Config
from .db import insert_rows
from .ingest import StepResult, now_utc
from .sources import android
from .story import fmt_dur

MIN_NIGHT = timedelta(hours=3)  # shorter sleeps are naps: no bedtime or wake time from them
NIGHT_GAP = timedelta(minutes=60)  # up for less than this: still the same night
MAX_SLEEP = timedelta(hours=24)
BURST_STEPS = 1500  # steps within one hour that are worth telling
MAX_HOUR_STEPS = 50_000


def settings(cfg: Config | None) -> dict:
    """`[health]` with defaults."""
    return {"phone": bool(((cfg.health if cfg else None) or {}).get("phone", False))}


def read_items(home: Path, cfg: Config, d: date) -> tuple[list[dict], int, int]:
    """Items overlapping story day d, one per id. -> (items, malformed, files)."""
    start, end = cfg.clock.bounds(d)
    root = android.inbox(home)
    if not root.is_dir():
        return [], 0, 0
    days = [start.date() + timedelta(days=i) for i in range(-2, 3)]
    by_id: dict[str, dict] = {}
    bad = files = 0
    for dev_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        for day in days:
            p = dev_dir / f"health-{day.isoformat()}.jsonl"
            if not p.exists():
                continue
            files += 1
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                    dev, kind, hid = str(r["device_id"]), r["type"], str(r["id"])
                    s, e = android._ms(r["start_ms"]), android._ms(r["end_ms"])
                    count = int(r["count"]) if kind == "steps" else None
                    received = int(r.get("received_ms") or 0)
                    limit = MAX_SLEEP if kind == "sleep" else timedelta(hours=1)
                    if (not android.R_DEVICE.match(dev) or dev != dev_dir.name or kind not in ("sleep", "steps")
                            or e <= s or e - s > limit or (count is not None and not 0 <= count <= MAX_HOUR_STEPS)):
                        bad += 1
                        continue
                except (ValueError, KeyError, TypeError, OSError, OverflowError):
                    bad += 1
                    continue
                old = by_id.get(hid)
                if old is None or received >= old["received"]:
                    by_id[hid] = {"id": hid, "device_id": dev, "kind": kind, "start": s, "end": e, "steps": count,
                                  "received": received, "file": p.name}
    items = sorted((x for x in by_id.values() if x["end"] > start and x["start"] < end), key=lambda x: (x["start"], x["kind"], x["id"]))
    return items, bad, files


def ingest(con, cfg: Config, home: Path, d: date) -> StepResult:
    """Phone sleep and steps of story day d. Anything touching a phone pause is dropped
    whole (a cut sleep would invent a bedtime)."""
    if not settings(cfg)["phone"]:
        con.execute("DELETE FROM bronze_health WHERE story_date = ?", [d])
        return StepResult(0, 0, "sleep and steps off ([health] phone = false)")
    items, bad, files = read_items(home, cfg, d)
    wins = pause.windows(home, "phone")
    kept = [x for x in items if pause.clip(x["start"], x["end"], wins) == [(x["start"], x["end"])]]
    ts = now_utc()
    con.execute("BEGIN")
    con.execute("DELETE FROM bronze_health WHERE story_date = ?", [d])
    if kept:
        insert_rows(con, "bronze_health", [
            (d, x["device_id"], x["id"], x["kind"], x["start"], x["end"], x["steps"], x["file"], ts) for x in kept
        ])
    con.execute("COMMIT")
    return StepResult(len(items) + bad, len(kept), f"files={files} malformed={bad} paused={len(items) - len(kept)}")


def _nights(sleeps: list[tuple]) -> list[tuple]:
    """(start, end) sessions -> nights (start, end, asleep seconds): overlaps counted once,
    short wake-ups bridged."""
    out: list[list] = []
    for s, e in sorted(sleeps):
        if out and s <= out[-1][1] + NIGHT_GAP:
            n = out[-1]
            n[2] += max(0, int((e - max(s, n[1])).total_seconds()))
            n[1] = max(n[1], e)
        else:
            out.append([s, e, int((e - s).total_seconds())])
    return [tuple(n) for n in out]


def build(con, d: date) -> StepResult:
    """bronze_health -> silver_health (kind 'sleep': value = seconds asleep; 'steps': one row per hour)."""
    rows = con.execute("SELECT kind, start_utc, end_utc, steps FROM bronze_health WHERE story_date = ?", [d]).fetchall()
    hours: dict = {}
    for kind, s, e, n in rows:
        if kind == "steps":  # two phones carried together: the larger hour, never the sum
            old = hours.get(s)
            hours[s] = (max(e, old[0]), max(n, old[1])) if old else (e, n)
    out = [(d, "sleep", s, e, v) for s, e, v in _nights([(r[1], r[2]) for r in rows if r[0] == "sleep"])]
    out += [(d, "steps", s, e, n) for s, (e, n) in sorted(hours.items())]
    con.execute("BEGIN")
    con.execute("DELETE FROM silver_health WHERE story_date = ?", [d])
    if out:
        insert_rows(con, "silver_health", out)
    con.execute("COMMIT")
    return StepResult(len(rows), len(out), "")


def gold(con, cfg: Config, d: date, window=None) -> dict | None:
    """The `health` block of gold_daily_metrics: the night the person woke from on day d
    and the day's steps (both cut to a part's `window`). None when there is nothing."""
    if not settings(cfg)["phone"]:
        return None
    start, end = cfg.clock.bounds(d)
    lo, hi = (window.start, window.end) if window else (start, end)
    rows = con.execute("SELECT kind, start_utc, end_utc, value FROM silver_health WHERE story_date = ? ORDER BY start_utc", [d]).fetchall()
    hm = lambda t: cfg.clock.tz.to_local(t).strftime("%H:%M")  # noqa: E731
    out: dict = {}
    nights = [r for r in rows if r[0] == "sleep" and lo < r[2] <= hi and r[3] >= MIN_NIGHT.total_seconds()]
    if nights:
        _, s, e, asleep = max(nights, key=lambda r: r[3])
        out |= {"bedtime": hm(s), "wake": hm(e), "sleep_sec": int(asleep)}
    hours = [r for r in rows if r[0] == "steps" and lo <= r[1] < hi and r[3] > 0]
    if hours:
        out["steps"] = int(sum(r[3] for r in hours))
        _, s, e, n = max(hours, key=lambda r: r[3])
        if n >= BURST_STEPS:
            out["burst"] = {"from": hm(s), "to": hm(e), "steps": int(n)}
    return out or None


def for_input(block: dict | None) -> dict | None:
    """The gold block as the narrator reads it."""
    if not block:
        return None
    out = {}
    if "bedtime" in block:
        out |= {"slept_from": block["bedtime"], "woke_at": block["wake"], "slept": fmt_dur(block["sleep_sec"])}
    if "steps" in block:
        out["steps"] = block["steps"]
    if "burst" in block:
        out["steps_burst"] = block["burst"]
    return out


R_WORDS = re.compile(r"(?i)\b(sleep\w*|slept|asleep|woke|wake[- ]?up|bedtime|steps|walk(?:s|ed|ing)?|tidur\w*|bangun|langkah|jalan kaki)\b")


def shared_text_errors(ep: dict, inp: dict) -> list[str]:
    """The title and the tagline go onto posters and reels: nothing about sleep or steps
    there. Only checked when INPUT has health facts."""
    h = inp.get("health")
    if not h:
        return []
    values = [str(v) for v in (h.get("slept_from"), h.get("woke_at"), h.get("slept")) if v]
    for n in (h.get("steps"), (h.get("steps_burst") or {}).get("steps")):
        if n and n >= 100:
            values += [str(n), f"{n:,}", f"{n:,}".replace(",", ".")]
    errs = []
    for key in ("title", "tagline"):
        text = ep.get(key) or ""
        if R_WORDS.search(text) or any(v in text for v in values):
            errs.append(f"{key}: it is shown on posters and reels, so it must not mention sleep or steps (INPUT.health); write another one")
    return errs
