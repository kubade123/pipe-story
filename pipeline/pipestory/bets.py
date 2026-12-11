"""Predictions as bets (F2). The narrator's "next time" prediction can carry a `bet`: a claim
from a small fixed menu that the data can settle the next day, with no model involved.

    next_time.bet = {"kind": "screen_less", "app": "YouTube"?}

Kinds (compared with the episode's own day): screen_less / screen_more (PC screen time),
start_earlier / start_later (first activity of the day), app_less / app_more (one app's time,
`app` is a name from that day's top apps). A prediction without a bet, or with a day that has
no data to compare, is "unknown" (ga bisa dicek): never guessed.

Verdicts: hit (kebukti), miss (meleset), unknown, pending (the next day is not built yet).
The owner may take a side on a prediction (agree / disagree); `<home>/bets.json` holds only
those sides: {"v": 1, "sides": {"2026-11-27": "agree"}}. Verdicts are always recomputed from
`gold_daily_metrics` and the episode JSON, so there is nothing to get out of step.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import date, timedelta
from pathlib import Path

from .config import Config, Paths

KINDS = ("screen_less", "screen_more", "start_earlier", "start_later", "app_less", "app_more")
SIDES = ("agree", "disagree")
MIN_SEC = 300  # a difference under 5 minutes is noise
MIN_RATIO = 0.10  # ... and so is one under 10%
MIN_START_MIN = 10  # a start within 10 minutes of yesterday's is "the same"
MIN_DAY_SEC = 600  # a next day with less screen time than this has nothing to compare
SCORE_DAYS = 60
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ------------------------------------------------------------- the claim --


def valid_bet(raw, day: dict | None = None) -> dict | None:
    """The model's `bet`, or None when it is not one the checker understands. `day` is the
    INPUT day facts: a start bet needs a first activity, an app bet an app named in top_apps."""
    if not isinstance(raw, dict) or raw.get("kind") not in KINDS:
        return None
    kind = raw["kind"]
    day = day or {}
    if kind.startswith("start_") and not day.get("first_activity"):
        return None
    if kind.startswith("app_"):
        names = {str(a.get("name", "")).lower(): a["name"] for a in day.get("top_apps") or [] if a.get("name")}
        name = names.get(str(raw.get("app") or "").strip().lower())
        return {"kind": kind, "app": name} if name else None
    return {"kind": kind}


def _clock(s) -> int | None:
    m = re.match(r"^(\d{1,2}):(\d{2})$", str(s or ""))
    return int(m[1]) * 60 + int(m[2]) if m else None


def _app_sec(m: dict, name: str) -> int | None:
    from .story import app_name  # noqa: PLC0415

    for a in m.get("top_apps") or []:
        if name.lower() in (str(a.get("display_name", "")).lower(), app_name(a.get("app_key")).lower()):
            return int(a.get("active_sec", 0)) + int(a.get("passive_sec", 0))
    return 0 if m.get("top_apps") else None  # not among the day's top apps: (almost) none


def _more_less(before: float, after: float, more: bool) -> bool:
    step = max(MIN_SEC, MIN_RATIO * before)
    return after >= before + step if more else after <= before - step


def check(bet: dict | None, before: dict | None, after: dict | None) -> str:
    """Settle a bet: `before` is the episode day's metrics, `after` the next day's. -> hit | miss | unknown."""
    bet = valid_bet(bet, {"first_activity": (before or {}).get("first_activity_local"), "top_apps": [
        {"name": a.get("display_name")} for a in (before or {}).get("top_apps") or []]}) if bet else None
    if not bet or not before or not after:
        return "unknown"
    if int((after.get("totals") or {}).get("screen_sec", 0)) < MIN_DAY_SEC:
        return "unknown"
    kind = bet["kind"]
    more = kind.endswith(("_more", "_later"))
    if kind.startswith("screen_"):
        a, b = (int((x.get("totals") or {}).get("screen_sec", 0)) for x in (before, after))
        if a < MIN_DAY_SEC:
            return "unknown"
        return "hit" if _more_less(a, b, more) else "miss"
    if kind.startswith("start_"):
        a, b = _clock(before.get("first_activity_local")), _clock(after.get("first_activity_local"))
        if a is None or b is None:
            return "unknown"
        return "hit" if (b >= a + MIN_START_MIN if more else b <= a - MIN_START_MIN) else "miss"
    a, b = _app_sec(before, bet["app"]), _app_sec(after, bet["app"])
    if not a or a < MIN_SEC or b is None:
        return "unknown"
    return "hit" if _more_less(a, b, more) else "miss"


def you_right(side: str | None, verdict: str) -> bool | None:
    """Did the owner call it? Only for a bet that was settled and a side that was taken."""
    if side not in SIDES or verdict not in ("hit", "miss"):
        return None
    return (side == "agree") == (verdict == "hit")


# ------------------------------------------------------------- storage --


def path(home: Path) -> Path:
    return home / "bets.json"


def _sides(home: Path) -> dict[str, str]:
    try:
        d = json.loads(path(home).read_text(encoding="utf-8-sig"))
        s = d.get("sides") if isinstance(d, dict) else None
        if isinstance(s, dict):
            return {k: v for k, v in s.items() if ISO.match(str(k)) and v in SIDES}
    except (OSError, ValueError):
        pass
    return {}


def _side_ms(home: Path) -> dict[str, int]:
    try:
        d = json.loads(path(home).read_text(encoding="utf-8-sig"))
        m = d.get("ms") if isinstance(d, dict) else None
        if isinstance(m, dict):
            return {k: int(v) for k, v in m.items() if ISO.match(str(k)) and isinstance(v, int)}
    except (OSError, ValueError):
        pass
    return {}


def set_side(home: Path, day: str, side: str | None, ms: int | None = None) -> dict:
    """Take a side on the prediction of an episode day (None / 'none' takes it back).
    `ms` (a phone's tap, applied later) only counts when it is newer than what is stored: the latest wins."""
    if not ISO.match(day or ""):
        raise ValueError("give --date YYYY-MM-DD")
    if side not in (*SIDES, None, "none"):
        raise ValueError("side is agree, disagree or none")
    sides, stamps = _sides(home), _side_ms(home)
    if ms is not None and ms <= stamps.get(day, 0):
        return {"date": day, "side": sides.get(day)}
    if side in SIDES:
        sides[day] = side
    else:
        sides.pop(day, None)
    stamps[day] = ms if ms is not None else int(time.time() * 1000)
    p = path(home)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps({"v": 1, "sides": dict(sorted(sides.items())), "ms": dict(sorted(stamps.items()))}, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)
    return {"date": day, "side": sides.get(day)}


def episode_bet(home: Path, day: str) -> dict | None:
    """The prediction line and bet of an episode day, from its JSON."""
    try:
        e = json.loads((Paths(home).episodes / f"{day}.json").read_text(encoding="utf-8"))
        nt = e["next_time"]
        return {"prediction": str(nt.get("prediction") or ""), "bet": nt.get("bet") if isinstance(nt.get("bet"), dict) else None,
                "language": e.get("language") or "en"}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _metrics(home: Path, days: list[str], con=None) -> dict[str, dict]:
    """gold_daily_metrics of these days (read-only; nothing when there is no database yet).
    `con`: the pipeline's own open connection (a second one on the same file is not allowed)."""
    p = Paths(home).db
    if not days or (con is None and not p.exists()):
        return {}
    import duckdb  # noqa: PLC0415

    own = con is None
    try:
        con = con or duckdb.connect(str(p), read_only=True)
    except duckdb.Error:
        return {}
    try:
        rows = con.execute(
            f"SELECT story_date, metrics_json FROM gold_daily_metrics WHERE story_date IN ({','.join('?' * len(days))})", [date.fromisoformat(x) for x in days]
        ).fetchall()
        return {r[0].isoformat(): json.loads(r[1]) for r in rows}
    except (duckdb.Error, ValueError):
        return {}
    finally:
        if own:
            con.close()


def _one(home: Path, day: str, metrics: dict[str, dict], sides: dict[str, str]) -> dict | None:
    """The settled bet of the episode `day` (settled by the day after it), or None when that day has no episode."""
    e = episode_bet(home, day)
    if not e:
        return None
    nxt = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    verdict = check(e["bet"], metrics.get(day), metrics.get(nxt)) if nxt in metrics else "pending"
    side = sides.get(day)
    return {"date": day, "settled_on": nxt, "prediction": e["prediction"], "bet": e["bet"], "verdict": verdict, "side": side, "you_right": you_right(side, verdict)}


def yesterday(home: Path, d: date) -> dict | None:
    """The bet made by the episode before day `d`, settled by `d` ("Prediksi kemarin")."""
    day = (d - timedelta(days=1)).isoformat()
    m = _metrics(home, [day, d.isoformat()])
    r = _one(home, day, m, _sides(home))
    return r if r and r["verdict"] != "pending" else None


def score(home: Path, today: date, days: int = SCORE_DAYS) -> dict:
    """Narrator vs owner over the last `days` days: how many bets hit, and how often the owner called it."""
    ds = [(today - timedelta(days=i)).isoformat() for i in range(days + 1)]
    m = _metrics(home, ds)
    sides = _sides(home)
    hit = miss = unknown = right = sided = 0
    for day in ds[1:]:
        r = _one(home, day, m, sides)
        if not r:
            continue
        v = r["verdict"]
        hit += v == "hit"
        miss += v == "miss"
        unknown += v == "unknown"
        if r["you_right"] is not None:
            sided += 1
            right += r["you_right"]
    return {"days": days, "narrator": {"hit": hit, "of": hit + miss}, "you": {"right": right, "of": sided}, "unknown": unknown}


def show(home: Path, cfg: Config, d: date) -> dict:
    e = episode_bet(home, d.isoformat())
    own = {"checkable": bool(e and e["bet"]), "side": _sides(home).get(d.isoformat())}  # the prediction of this very episode
    return {"date": d.isoformat(), "yesterday": yesterday(home, d), "own": own, "score": score(home, cfg.clock.today())}


def export_view(home: Path, con=None) -> None:
    """`bets_view.json`: what the phone shows per episode day ("Prediksi kemarin", whether the
    prediction can be bet on) and the score. The PC sync service serves it (sides and ratings it reads itself)."""
    eps = sorted(p.stem for p in Paths(home).episodes.glob("*.json") if ISO.match(p.stem))[-SCORE_DAYS:]
    if not eps:
        return
    today = Config.load(home).clock.today()
    prev = {d: (date.fromisoformat(d) - timedelta(days=1)).isoformat() for d in eps}
    m = _metrics(home, sorted({*eps, *prev.values()}), con)
    sides = _sides(home)
    days = {}
    for d in eps:
        r = _one(home, prev[d], m, sides)
        y = {k: r[k] for k in ("date", "prediction", "verdict")} if r and r["verdict"] != "pending" else None
        e = episode_bet(home, d)
        days[d] = {"yesterday": y, "checkable": bool(e and e["bet"])}
    out = {"v": 1, "days": days, "score": score(home, today)}
    p = home / "bets_view.json"
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)
