"""Builds a synthetic Chrome `User Data` folder with real Chrome History
schema tables (urls, visits) for tests."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from pipestory.timeutil import utc_to_webkit

LINK, TYPED, AUTO_SUBFRAME = 0, 1, 3
CHAIN = 0x30000000  # CHAIN_START | CHAIN_END qualifiers


def local(day: int, hm: str, offset_h: int = 7) -> datetime:
    return datetime.fromisoformat(f"2026-11-{day:02d}T{hm}:00") - timedelta(hours=offset_h)


def make_history(path: Path, visits: list[tuple[datetime, str, str, int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE urls(id INTEGER PRIMARY KEY AUTOINCREMENT, url LONGVARCHAR, title LONGVARCHAR,
            visit_count INTEGER DEFAULT 0 NOT NULL, typed_count INTEGER DEFAULT 0 NOT NULL,
            last_visit_time INTEGER NOT NULL, hidden INTEGER DEFAULT 0 NOT NULL);
        CREATE TABLE visits(id INTEGER PRIMARY KEY, url INTEGER NOT NULL, visit_time INTEGER NOT NULL,
            from_visit INTEGER, transition INTEGER DEFAULT 0 NOT NULL, segment_id INTEGER,
            visit_duration INTEGER DEFAULT 0 NOT NULL, incremented_omnibox_typed_score BOOLEAN DEFAULT FALSE NOT NULL);
        """
    )
    for t, url, title, trans in visits:
        wk = utc_to_webkit(t)
        cur = con.execute("INSERT INTO urls(url, title, visit_count, last_visit_time) VALUES (?,?,1,?)", (url, title, wk))
        con.execute(
            "INSERT INTO visits(url, visit_time, transition, visit_duration) VALUES (?,?,?,?)",
            (cur.lastrowid, wk, trans | CHAIN, 30_000_000),
        )
    con.commit()
    con.close()


DEFAULT_VISITS = [
    (local(27, "09:01"), "https://stackoverflow.com/questions/1234567/partition-pruning?answertab=votes#tab-top", "Partition pruning - Stack Overflow", LINK),
    (local(27, "09:05"), "https://github.com/duckdb/duckdb", "duckdb/duckdb", TYPED),
    (local(27, "09:06"), "https://ads.example.net/frame", "ad", AUTO_SUBFRAME),
    (local(27, "09:07"), "chrome://settings/", "Settings", TYPED),
    (local(27, "09:10"), "https://www.mybank.com/accounts?id=42", "My Bank", TYPED),
    (local(27, "10:00"), "https://www.youtube.com/watch?v=jfKfPfyJRdk", "lofi beats - YouTube", LINK),
    (local(27, "10:31"), "https://www.reddit.com/r/dataengineering/", "Reddit - dataengineering", LINK),
    (local(27, "10:33"), "https://news.ycombinator.com/item?id=4242", "Hacker News", LINK),
    (local(27, "10:36"), "https://en.wikipedia.org/wiki/Byzantine_fault", "Byzantine fault - Wikipedia", LINK),
    (local(27, "10:38"), "https://en.wikipedia.org/wiki/Paxos_(computer_science)", "Paxos - Wikipedia", LINK),
    (local(27, "10:41"), "https://www.youtube.com/watch?v=xyz", "Some talk - YouTube", LINK),
    (local(27, "10:44"), "https://www.reddit.com/r/programming/", "Reddit - programming", LINK),
    (local(27, "23:31"), "https://docs.python.org/3/library/sqlite3.html", "sqlite3 — DB-API 2.0 interface", LINK),
    (local(27, "23:40"), "https://docs.python.org/3/library/zoneinfo.html", "zoneinfo", LINK),
    (local(27, "23:45"), "https://github.com/duckdb/duckdb/issues", "Issues", LINK),
    (local(27, "23:50"), "https://stackoverflow.com/questions/7654321/x", "x - Stack Overflow", LINK),
    (local(27, "23:52"), "https://duckdb.org/docs/", "DuckDB docs", LINK),
    (local(28, "05:00"), "https://github.com/next-day", "next day", LINK),
]
PROFILE1_VISITS = [
    (local(27, "10:34"), "https://example.org/a?token=SECRET123", "Example", LINK),
]


def make_user_data(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "Local State").write_text(
        json.dumps({"profile": {"info_cache": {"Default": {"name": "Person 1"}, "Profile 1": {"name": "Work"}}}}), encoding="utf-8"
    )
    make_history(root / "Default" / "History", DEFAULT_VISITS)
    (root / "Default" / "History-journal").write_bytes(b"")
    make_history(root / "Profile 1" / "History", PROFILE1_VISITS)
    return root
