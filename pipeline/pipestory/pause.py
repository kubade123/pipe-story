"""Paused windows (0.16): what was recorded while the owner paused PipeStory never
reaches bronze, Stats or an episode, also when it is read later.

Sources of the windows:

* `pause_log.jsonl` in the data folder (the desktop app and the sync service write it,
  app/src-tauri/src/sync/pause.rs): `{target: "pc"|"phone", action: "pause"|"resume",
  at_ms, until_ms (null = until resumed), forever}`.
* the collector's own `paused` segments (the PC was paused while it ran, also through
  `pipestory-collector pause` or a version before 0.16).
* the collector's pause file `pause_until` when it is on right now (`forever` or an
  instant), from the last segment that was not paused.

Chrome history and the phone's usage and songs are read after the fact; their rows
inside a window are dropped at ingest (ingest.py, sources/android.py, music.py).
"""

from __future__ import annotations

import bisect
import json
from datetime import datetime, timezone
from pathlib import Path

LOG = "pause_log.jsonl"
FOREVER = datetime(9999, 1, 1)

Window = tuple[datetime, datetime]


def _ms(v) -> datetime:
    return datetime.fromtimestamp(int(v) / 1000.0, tz=timezone.utc).replace(tzinfo=None)


def merge(wins: list[Window]) -> list[Window]:
    out: list[Window] = []
    for s, e in sorted(w for w in wins if w[1] > w[0]):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def from_log(entries: list[dict], target: str) -> list[Window]:
    """The log's entries for one target -> paused windows (merged). A pause replaces an
    open one; a resume ends it; an open "until resumed" pause runs to FOREVER."""
    wins: list[Window] = []
    cur: Window | None = None
    rows = []
    for r in entries:
        try:
            if r.get("target") != target or r.get("action") not in ("pause", "resume", "expired"):
                continue
            at = _ms(r["at_ms"])
            until = _ms(r["until_ms"]) if r.get("until_ms") is not None else FOREVER
            rows.append((at, r["action"], until))
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
    for at, action, until in sorted(rows, key=lambda x: x[0]):
        if action == "expired":  # a phone pause the PC heard of after it was over
            wins.append((at, until))
            continue
        if cur is not None:
            wins.append((cur[0], min(cur[1], at)))
            cur = None
        if action == "pause":
            cur = (at, until)
    if cur is not None:
        wins.append(cur)
    return merge(wins)


def read_log(home: Path) -> list[dict]:
    p = Path(home) / LOG
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            out.append(r)
    return out


def pause_file_window(home: Path, last_recorded: datetime | None, now: datetime) -> Window | None:
    """The collector's pause file, when it is on now: from the last time something was
    recorded (or now) to its end."""
    p = Path(home) / "pause_until"
    try:
        text = p.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if text == "forever":
        end = FOREVER
    else:
        try:
            t = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        end = t.astimezone(timezone.utc).replace(tzinfo=None) if t.tzinfo else t
        if end <= now:
            return None
    start = last_recorded if last_recorded is not None and last_recorded < now else now
    return (start, end)


def windows(home: Path | None, target: str, extra: list[Window] | None = None) -> list[Window]:
    wins = list(extra or [])
    if home is not None:
        wins += from_log(read_log(home), target)
    return merge(wins)


def inside(t: datetime, wins: list[Window]) -> bool:
    """t falls in a window (start inclusive, end exclusive). `wins` merged and sorted."""
    i = bisect.bisect_right(wins, (t, FOREVER)) - 1
    return i >= 0 and wins[i][0] <= t < wins[i][1]


def clip(s: datetime, e: datetime, wins: list[Window]) -> list[Window]:
    """The parts of [s, e) outside every window."""
    parts: list[Window] = []
    cur = s
    for ws, we in wins:
        if we <= cur:
            continue
        if ws >= e:
            break
        if ws > cur:
            parts.append((cur, ws))
        cur = max(cur, we)
        if cur >= e:
            break
    if cur < e:
        parts.append((cur, e))
    return parts
