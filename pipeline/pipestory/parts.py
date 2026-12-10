"""Several episodes a day (0.17): the keying and scheduling layer.

An episode is `story_date` + `part` (1..N). Part 1 keeps the plain-date id and files
(`2026-12-02`, `episodes/2026-12-02.json`), so every day built before 0.17 is part 1
with no window (= the whole day). Part N >= 2 has the id `2026-12-02-p2`.

A part's window is the UTC time span it covers: from the end of the part before it (or
the day start) up to when it was built ("Build new episode") or the end of the day (the
morning build tells the rest of the day). The narrator only ever sees the beats inside
the window; nothing here touches how an episode is written."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime

from .config import Config

# Less than this much new screen + phone time since the last episode: no filler episode.
MIN_NEW_SEC = 10 * 60
MAX_PARTS = 9
_ID = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:-p([2-9]))?$")


def episode_id(d: date | str, part: int = 1) -> str:
    d = d if isinstance(d, str) else d.isoformat()
    return d if part <= 1 else f"{d}-p{part}"


def parse_id(s: str) -> tuple[date, int]:
    m = _ID.match(s or "")
    if not m:
        raise ValueError(f"not an episode id: {s!r}")
    return date.fromisoformat(m.group(1)), int(m.group(2) or 1)


@dataclass
class Window:
    start: datetime  # naive UTC
    end: datetime

    def label(self, cfg: Config) -> str:
        a, b = cfg.clock.tz.to_local(self.start), cfg.clock.tz.to_local(self.end)
        return f"{a:%H:%M}-{b:%H:%M}"


def part_rows(con, d: date) -> list[tuple[int, datetime | None, datetime | None]]:
    """[(part, window_start, window_end)] of day d's story episodes, in order."""
    return con.execute(
        "SELECT part, window_start_utc, window_end_utc FROM gold_episodes WHERE story_date = ? AND mode = 'story' ORDER BY part", [d]
    ).fetchall()


def screen_sec(con, d: date, start: datetime, end: datetime) -> int:
    """PC + phone time (active or passive) inside [start, end) of day d, clipped to the window."""
    return int(
        con.execute(
            "SELECT coalesce(sum(greatest(0, epoch(least(end_utc, ?)) - epoch(greatest(start_utc, ?)))), 0) "
            "FROM silver_activity_timeline WHERE story_date = ? AND state IN ('active', 'passive') AND start_utc < ? AND end_utc > ?",
            [end, start, d, end, start],
        ).fetchone()[0]
    )


def last_end(con, cfg: Config, d: date) -> datetime | None:
    """Where the day's episodes stop: None before the first one; the day end when a
    part has no window (an episode built whole, as before 0.17)."""
    rows = part_rows(con, d)
    if not rows:
        return None
    _, day_end = cfg.clock.bounds(d)
    return max((r[2] or day_end) for r in rows)


def next_window(con, cfg: Config, d: date, now: datetime) -> Window:
    """What a new episode of day d would cover: since the last one (or the day start),
    up to `now` (never past the day's end)."""
    start, end = cfg.clock.bounds(d)
    prev = last_end(con, cfg, d)
    return Window(prev or start, min(now, end))


def next_part(con, d: date) -> int:
    rows = part_rows(con, d)
    return (max(r[0] for r in rows) + 1) if rows else 1


def has_new_activity(con, cfg: Config, d: date, w: Window) -> tuple[bool, int]:
    sec = screen_sec(con, d, w.start, w.end) if w.end > w.start else 0
    return sec >= MIN_NEW_SEC, sec


def open_remainder(con, cfg: Config, d: date) -> Window | None:
    """The part of a finished day that no episode covers yet and that has enough to
    tell (a day with an on-demand episode at noon still owes its evening). None when
    the day has no episode yet (the whole-day build handles it) or is covered."""
    rows = part_rows(con, d)
    if not rows:
        return None
    _, day_end = cfg.clock.bounds(d)
    prev = last_end(con, cfg, d)
    if prev is None or prev >= day_end:
        return None
    w = Window(prev, day_end)
    return w if has_new_activity(con, cfg, d, w)[0] else None
