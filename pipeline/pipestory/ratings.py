"""One-tap story rating (I1): "Kerasa kayak hari gua?" yes / so-so / no, plus optional reasons.

`<home>/ratings.json`: {"v": 1, "ratings": {"2026-11-27": {"rating": "yes|so|no", "reasons": [...], "ms": 0}}}.
Local only. The narrator gets a tiny hint (`hint`): counts of the last week's ratings and any
reason picked twice, as codes, never anyone's words; the prompt rule turns it into gentle
guidance ("too long twice -> shorter")."""

from __future__ import annotations

import json
import os
import re
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

RATINGS = ("yes", "so", "no")
REASONS = ("too_long", "wrong_fact", "not_funny", "too_shallow", "other")
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HINT_DAYS = 7
HINT_REPEAT = 2  # a reason must come up this often before the narrator hears of it


def path(home: Path) -> Path:
    return home / "ratings.json"


def load(home: Path) -> dict[str, dict]:
    try:
        d = json.loads(path(home).read_text(encoding="utf-8-sig"))
        r = d.get("ratings") if isinstance(d, dict) else None
        if isinstance(r, dict):
            return {k: v for k, v in r.items() if ISO.match(str(k)) and isinstance(v, dict) and v.get("rating") in RATINGS}
    except (OSError, ValueError):
        pass
    return {}


def _save(home: Path, ratings: dict[str, dict]) -> None:
    p = path(home)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps({"v": 1, "ratings": dict(sorted(ratings.items()))}, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def set_rating(home: Path, day: str, rating: str | None, reasons: list[str] | None = None, ms: int | None = None) -> dict | None:
    """Rate an episode day (again to change it; None / 'none' takes the rating back).
    Reasons only count for "so-so" and "no". `ms` (a phone's tap, applied later) only counts when it is newer."""
    if not ISO.match(day or ""):
        raise ValueError("give --date YYYY-MM-DD")
    if rating not in (*RATINGS, None, "none"):
        raise ValueError("rating is yes, so or no")
    all_ = load(home)
    if ms is not None and ms <= int(all_.get(day, {}).get("ms") or 0):
        return all_.get(day)
    if rating in RATINGS:
        why = [x for x in dict.fromkeys(reasons or []) if x in REASONS] if rating != "yes" else []
        all_[day] = {"rating": rating, "reasons": why, "ms": ms if ms is not None else int(time.time() * 1000)}
    else:
        all_.pop(day, None)
    _save(home, all_)
    return all_.get(day)


def summary(home: Path, today: date, days: int = 30) -> dict:
    """The Stats card: counts and the most common reasons over the last `days` days."""
    lo = (today - timedelta(days=days)).isoformat()
    rows = [v for k, v in load(home).items() if k >= lo]
    c = Counter(v["rating"] for v in rows)
    why = Counter(r for v in rows for r in v.get("reasons") or [])
    return {"days": days, "total": len(rows), "yes": c["yes"], "so": c["so"], "no": c["no"],
            "reasons": [{"reason": r, "n": n} for r, n in why.most_common()]}


def hint(home: Path, d: date) -> dict | None:
    """What the narrator may hear before writing day `d`: the last week's ratings as counts, and
    reasons that came up at least twice. None when there is nothing worth saying."""
    lo, hi = (d - timedelta(days=HINT_DAYS)).isoformat(), d.isoformat()
    rows = [v for k, v in load(home).items() if lo <= k < hi]
    reasons = Counter(r for v in rows for r in v.get("reasons") or [] if r != "other")
    again = {r: n for r, n in reasons.items() if n >= HINT_REPEAT}
    if not again:
        return None
    c = Counter(v["rating"] for v in rows)
    return {"days": HINT_DAYS, "rated": len(rows), "yes": c["yes"], "so": c["so"], "no": c["no"], "repeated": dict(sorted(again.items()))}
