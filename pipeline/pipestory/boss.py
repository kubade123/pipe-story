"""Weekly boss fight (Monday to Sunday story days).

The week's boss is a villain from the cast tracking: last week's most-appearing
villain on the first built day of the week, else the first villain of this week.
HP starts at 100 and is recomputed from the week's facts on every build, so a
rebuilt day can never be counted twice:

  hit   each focus arc >= 25 min: 1 HP per 6 min of focus (rounded down), max 40 a day
  bonus +10 per breakthrough beat / push / deploy / tests signal, max 2 a day
  heal  +5 each time the boss is the villain of a spiral beat that day, max +15 a day

No boss until the week has 2 days of data. Everything stored carries receipts
(time, minutes, what); the narrator gets the same facts and may joke about them."""

from __future__ import annotations

import json
from datetime import date, timedelta

START_HP = 100
MIN_ARC_SEC = 25 * 60
SEC_PER_HP = 6 * 60
MAX_HIT_DAY = 40
BONUS_HP, MAX_BONUS_DAY = 10, 2
HEAL_HP, MAX_HEAL_DAY = 5, 3  # 3 heals = +15
MIN_DAYS = 2
BONUS_SIGNALS = ("push", "deploy", "tests")


def enabled(cfg) -> bool:
    return bool((getattr(cfg, "boss", None) or {}).get("enabled", True))


def week_bounds(d: date) -> tuple[date, date]:
    mon = d - timedelta(days=d.weekday())
    return mon, mon + timedelta(days=6)


# ------------------------------------------------------------ pure HP math ---


def day_lines(arcs: list[dict], bonuses: list[dict], heals: list[dict]) -> dict:
    """One day's lines and totals from receipts [{time, minutes, what}] (time = "HH:MM").
    Caps: 40 damage from arcs, 2 bonuses, 3 heals."""
    lines, hit = [], 0
    for a in sorted(arcs, key=lambda x: x["time"]):
        if a["minutes"] * 60 < MIN_ARC_SEC:
            continue
        hp = min(a["minutes"] * 60 // SEC_PER_HP, MAX_HIT_DAY - hit)
        if hp <= 0:
            continue
        hit += hp
        lines.append({"kind": "hit", "hp": hp, **a})
    bonus = 0
    for b in sorted(bonuses, key=lambda x: x["time"])[:MAX_BONUS_DAY]:
        bonus += BONUS_HP
        lines.append({"kind": "bonus", "hp": BONUS_HP, **b})
    heal = 0
    for h in sorted(heals, key=lambda x: x["time"])[:MAX_HEAL_DAY]:
        heal += HEAL_HP
        lines.append({"kind": "heal", "hp": HEAL_HP, **h})
    lines.sort(key=lambda x: x["time"])
    return {"damage": hit + bonus, "heal": heal, "lines": lines}


def fold_week(days: list[dict], start: int = START_HP) -> list[int]:
    """HP after each day (clamped 0..100). Once the boss is down it stays down."""
    hp, out = start, []
    for day in days:
        if hp > 0:
            hp = max(0, min(START_HP, hp - day["damage"] + day["heal"]))
        out.append(hp)
    return out


# ---------------------------------------------------------------- the data ---


def _hm(cfg, t) -> str:
    return cfg.clock.tz.to_local(t).strftime("%H:%M")


def pick_boss(con, week_start: date, d: date) -> dict | None:
    """Last week's most-appearing villain (days, then screen time); none -> the
    first villain seen this week up to d."""
    prev = week_start - timedelta(days=7)
    row = con.execute(
        "SELECT cast_id FROM silver_cast_appearances WHERE role = 'villain' AND story_date >= ? AND story_date < ? "
        "GROUP BY cast_id ORDER BY count(DISTINCT story_date) DESC, sum(active_sec) DESC, cast_id LIMIT 1",
        [prev, week_start],
    ).fetchone()
    if not row:
        row = con.execute(
            "SELECT cast_id FROM silver_cast_appearances WHERE role = 'villain' AND story_date >= ? AND story_date <= ? "
            "ORDER BY story_date, active_sec DESC, cast_id LIMIT 1",
            [week_start, d],
        ).fetchone()
    if not row:
        return None
    r = con.execute(
        "SELECT cast_id, kind, ref_key, arg_max(display_name, story_date) FROM silver_cast_appearances WHERE cast_id = ? GROUP BY 1, 2, 3", [row[0]]
    ).fetchone()
    return {"cast_id": r[0], "kind": r[1], "ref": r[2], "name": r[3]}


def day_facts(con, cfg, day: date, boss: dict) -> dict:
    from .story import app_name  # noqa: PLC0415

    arcs = [
        {"time": _hm(cfg, s), "minutes": int(sec) // 60, "what": app_name(app)}
        for s, sec, app in con.execute(
            "SELECT start_utc, active_sec, primary_app FROM silver_focus_arcs WHERE story_date = ? AND active_sec >= ? ORDER BY start_utc", [day, MIN_ARC_SEC]
        ).fetchall()
    ]
    bonuses = [
        {"time": t, "minutes": 0, "what": "breakthrough"}
        for (t,) in con.execute("SELECT start_local FROM silver_story_beats WHERE story_date = ? AND beat_type = 'breakthrough'", [day]).fetchall()
    ]
    bonuses += [
        {"time": t, "minutes": 0, "what": name}
        for name, t in con.execute(
            "SELECT name, first_local FROM silver_work_items WHERE story_date = ? AND kind = 'signal' AND name IN ('push','deploy','tests')", [day]
        ).fetchall()
    ]
    heals = []
    villain_today = con.execute(
        "SELECT 1 FROM silver_cast_appearances WHERE story_date = ? AND cast_id = ? AND role = 'villain'", [day, boss["cast_id"]]
    ).fetchone()
    if villain_today:
        for t, dur, cids in con.execute(
            "SELECT start_local, duration_sec, cast_ids FROM silver_story_beats WHERE story_date = ? AND beat_type = 'spiral'", [day]
        ).fetchall():
            if boss["cast_id"] in json.loads(cids or "[]"):
                heals.append({"time": t, "minutes": int(dur or 0) // 60, "what": boss["name"]})
    return day_lines(arcs, bonuses, heals)


def _week_state(con, cfg, week_start: date, upto: date) -> dict | None:
    wk_end = week_start + timedelta(days=6)
    data_days = [r[0] for r in con.execute(
        "SELECT story_date FROM gold_daily_metrics WHERE story_date >= ? AND story_date <= ? ORDER BY story_date", [week_start, min(upto, wk_end)]
    ).fetchall()]
    if len(data_days) < MIN_DAYS:
        return None
    boss = pick_boss(con, week_start, data_days[-1])
    if not boss:
        return None
    days = [{"date": x.isoformat(), **day_facts(con, cfg, x, boss)} for x in data_days]
    hps = fold_week(days)
    for dd, hp in zip(days, hps):
        dd["hp"] = hp
    hp = hps[-1]
    ended = upto >= wk_end
    last = days[-1]
    return {
        "week_start": week_start.isoformat(),
        "week_end": wk_end.isoformat(),
        "boss": boss,
        "hp": hp,
        "max_hp": START_HP,
        "days_of_data": len(data_days),
        "day": last["date"],
        "today": {"damage": last["damage"], "heal": last["heal"], "lines": last["lines"]},
        "days": [{k: x[k] for k in ("date", "damage", "heal", "hp")} for x in days],
        "result": ("won" if hp <= 0 else "fled") if ended or hp <= 0 else None,
    }


def for_day(con, cfg, d: date) -> dict | None:
    """The boss state as of story day d, or None (too early in the week / no villain).
    On the first day of a new week (no boss yet) last week's final result shows."""
    mon, _ = week_bounds(d)
    st = _week_state(con, cfg, mon, d)
    if st:
        return st
    prev = _week_state(con, cfg, mon - timedelta(days=7), mon - timedelta(days=1))
    return prev if prev and prev["result"] else None


def for_input(state: dict | None) -> dict | None:
    """The narrator's view: the facts and one gentle instruction."""
    if not state:
        return None
    return state | {
        "note": "The weekly boss fight: this week's boss is a villain from the cast. You MAY write one playful line about it "
        "(hp, today's hits or heals, or the result); never shame the person; skip it if it does not fit.",
    }

