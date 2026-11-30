"""Extra fixture days for M2 beat detection (timezone +07:00, day start 04:00).
Each day is a list of (local start, local end, app, title, state); a time
before 04:00 belongs to the next calendar morning, i.e. still the same story day.

* 2026-11-28 QUIET:      25 minutes of screen in the morning.
* 2026-11-29 LATE_NIGHT: an evening that runs past midnight to 02:30.
* 2026-11-30 SWITCHY:    a stretch of 2-minute hops across four apps (spiral without
                         Chrome history), then a new file (report.sql) appears later.
2026-11-27 (tests/fixtures/spool) is the NORMAL day with a Chrome RABBIT HOLE."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

OFFSET = timedelta(hours=7)

QUIET = [
    ("10:00", "10:25", "Code.exe", "notes.md - pipe-story - Visual Studio Code", "active"),
    ("10:25", "10:40", "Code.exe", "notes.md - pipe-story - Visual Studio Code", "idle"),
]

LATE_NIGHT = [
    ("20:00", "21:30", "Code.exe", "main.rs - pipe-story - Visual Studio Code", "active"),
    ("21:30", "22:00", "chrome.exe", "Rust book - Google Chrome", "active"),
    ("22:00", "23:20", "Code.exe", "main.rs - pipe-story - Visual Studio Code", "active"),
    ("23:20", "23:40", None, None, "locked"),
    ("23:40", "01:15", "WindowsTerminal.exe", "cargo test", "active"),
    ("01:15", "02:30", "Code.exe", "main.rs - pipe-story - Visual Studio Code", "active"),
]


def _switchy():
    rows = [("08:30", "09:30", "Code.exe", "main.rs - pipe-story - Visual Studio Code", "active")]
    apps = [
        ("slack.exe", "general - Slack"),
        ("chrome.exe", "Inbox - Google Chrome"),
        ("Code.exe", "main.rs - pipe-story - Visual Studio Code"),
        ("WindowsTerminal.exe", "git status"),
    ]
    t = datetime(2026, 11, 30, 9, 30)
    for i in range(14):
        app, title = apps[i % 4]
        rows.append((t.strftime("%H:%M"), (t + timedelta(minutes=2)).strftime("%H:%M"), app, title, "active"))
        t += timedelta(minutes=2)
    rows += [
        ("10:30", "12:00", None, None, "locked"),
        ("13:00", "14:30", "Code.exe", "main.rs - pipe-story - Visual Studio Code", "active"),
        ("14:30", "15:20", "Code.exe", "report.sql - pipe-story - Visual Studio Code", "active"),
    ]
    return rows


SWITCHY = _switchy()

DAYS = {date(2026, 11, 28): QUIET, date(2026, 11, 29): LATE_NIGHT, date(2026, 11, 30): SWITCHY}


def _utc(d: date, hm: str) -> datetime:
    h, m = map(int, hm.split(":"))
    local = datetime(d.year, d.month, d.day, h, m)
    if h < 4:
        local += timedelta(days=1)
    return local - OFFSET


def write_day(home: Path, d: date, rows=None) -> Path:
    rows = DAYS[d] if rows is None else rows
    p = home / "spool" / f"{d.isoformat()}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as f:
        for s, e, app, title, state in rows:
            f.write(
                json.dumps(
                    {
                        "v": 1,
                        "device_id": "win-test000000001",
                        "source": "windows",
                        "start_utc": _utc(d, s).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "end_utc": _utc(d, e).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "app_key": app,
                        "window_title": title,
                        "state": state,
                        "story_date": d.isoformat(),
                        "end_reason": "change",
                    }
                )
                + "\n"
            )
    return p
