"""Stats for the phone (0.17): the answers of `stats show` for the recent days, weeks and
months, written as small JSON files the paired phone fetches over the sync service
(`GET /v1/stats`, `GET /v1/stats/<period>.<from>`, app/src-tauri/src/sync/stats.rs).

Nothing new is computed: every page is what the desktop Stats page shows (`stats.show`:
PC and phone sessions together, the written paragraph in the story language, flavoured by
the day's storyteller). The phone keeps the files and shows the last ones it got, with the
time they were made, when the PC cannot be reached.

    <home>/stats/phone/index.json            {v, generated_utc, today, language, pages: {period: {from: sha12}}}
    <home>/stats/phone/<period>.<from>.json  one `stats.show` answer (from = first day of the period)

The index lists a short hash per page, so the phone fetches only what changed. Pages that
fall out of the window are deleted. Nothing here is sent anywhere but to a paired phone."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import i18n, stats
from .config import Config

#: how many periods of each kind the phone gets (the current one included)
WINDOW = {"day": 14, "week": 8, "month": 4}


def out_dir(home: Path) -> Path:
    return home / "stats" / "phone"


def _starts(kind: str, today: date) -> list[date]:
    """First days of the last WINDOW[kind] periods, newest first."""
    cur = stats.period_bounds(kind, today)[0]
    return [stats.shift(kind, cur, -i) for i in range(WINDOW[kind])]


def _write(p: Path, text: str) -> None:
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)


def export(home: Path, today: date | None = None, now: datetime | None = None) -> dict:
    """Write the pages and the index. A page that cannot be computed is left out (the
    phone keeps what it has); the answer lists what was written."""
    cfg = Config.load(home)
    today = today or cfg.clock.today()
    now = now or datetime.now(timezone.utc)
    lang = i18n.story_language(cfg)
    d = out_dir(home)
    d.mkdir(parents=True, exist_ok=True)
    pages: dict[str, dict[str, str]] = {k: {} for k in WINDOW}
    failed: list[str] = []
    for kind in WINDOW:
        for a in _starts(kind, today):
            try:
                page = stats.show(home, kind, a, today=today, lang=lang)
            except Exception as e:  # noqa: BLE001 - one bad period must not hide the others
                failed.append(f"{kind}.{a.isoformat()}: {e}")
                continue
            text = json.dumps(page, ensure_ascii=False, separators=(",", ":"))
            pages[kind][a.isoformat()] = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
            _write(d / f"{kind}.{a.isoformat()}.json", text)
    keep = {f"{k}.{a}.json" for k, m in pages.items() for a in m} | {"index.json"}
    for f in d.glob("*.json"):
        if f.name not in keep:
            f.unlink(missing_ok=True)
    index = {"v": 1, "generated_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "today": today.isoformat(), "language": lang, "pages": pages}
    _write(d / "index.json", json.dumps(index, ensure_ascii=False, separators=(",", ":")))
    return {"ok": True, "generated_utc": index["generated_utc"], "pages": {k: len(v) for k, v in pages.items()}, "failed": failed}
