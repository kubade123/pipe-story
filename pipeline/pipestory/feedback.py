"""Bet sides and ratings from the phone. The PC sync service (`POST /v1/feedback`) drops one small
file per tap in `<home>/feedback_inbox/`; this applies them (the latest timestamp wins, so a change
made on the PC after the tap stays) and deletes them. A file that does not validate is deleted too.

    {"kind": "side", "date": "2026-11-27", "side": "agree|disagree|none", "updated_ms": 1}
    {"kind": "rating", "date": "2026-11-27", "rating": "yes|so|no|none", "reasons": ["too_long"], "updated_ms": 1}
"""

from __future__ import annotations

import json
from pathlib import Path

from . import bets, ratings


def inbox(home: Path) -> Path:
    return home / "feedback_inbox"


def apply_inbox(home: Path) -> int:
    d = inbox(home)
    n = 0
    for p in sorted(d.glob("*.json")) if d.exists() else []:
        try:
            ev = json.loads(p.read_text(encoding="utf-8"))
            ms, day = int(ev["updated_ms"]), str(ev["date"])
            if ev["kind"] == "side":
                bets.set_side(home, day, ev["side"], ms=ms)
            elif ev["kind"] == "rating":
                reasons = ev.get("reasons") or []
                ratings.set_rating(home, day, ev["rating"], reasons if isinstance(reasons, list) else [], ms=ms)
            else:
                raise ValueError("kind")
            n += 1
        except (OSError, ValueError, TypeError, KeyError):
            pass
        p.unlink(missing_ok=True)
    return n
