"""Weekly boss fight: the HP math (caps, idempotent rebuild, week boundary) and the narrator input."""

import json
from datetime import date, datetime

import pytest

from pipestory import boss, db
from pipestory.config import Config

MON = date(2026, 11, 23)  # a Monday
cfg = Config(timezone="+00:00")  # local == UTC in these tests


def arc(time, minutes, what="VS Code"):
    return {"time": time, "minutes": minutes, "what": what}


# ------------------------------------------------------------- pure math ----


def test_arc_damage_is_one_hp_per_six_minutes_from_25_minutes():
    r = boss.day_lines([arc("09:00", 24), arc("10:00", 25), arc("11:00", 60)], [], [])
    assert [x["hp"] for x in r["lines"]] == [4, 10]  # 24 min is not an arc worth a hit; 25//6 = 4
    assert r["damage"] == 14 and r["heal"] == 0


def test_damage_from_arcs_is_capped_at_40_a_day():
    r = boss.day_lines([arc("09:00", 180), arc("13:00", 120)], [], [])  # 30 + 20 -> 30 + 10
    assert r["damage"] == 40 and [x["hp"] for x in r["lines"]] == [30, 10]


def test_bonus_is_10_each_max_two_a_day_on_top_of_the_arc_cap():
    sig = [{"time": f"1{i}:00", "minutes": 0, "what": "push"} for i in range(4)]
    r = boss.day_lines([arc("09:00", 300)], sig, [])
    assert r["damage"] == 40 + 20


def test_heal_is_5_each_max_15_a_day():
    r = boss.day_lines([], [], [arc(f"1{i}:00", 20, "GitHub") for i in range(5)])
    assert r["heal"] == 15 and r["damage"] == 0 and len(r["lines"]) == 3


def test_hp_never_above_100_and_stays_down_once_defeated():
    days = [{"damage": 0, "heal": 15}, {"damage": 60, "heal": 0}, {"damage": 60, "heal": 0}, {"damage": 0, "heal": 15}]
    assert boss.fold_week(days) == [100, 40, 0, 0]


# --------------------------------------------------- with a real database ----


@pytest.fixture
def con(tmp_path):
    c = db.connect(tmp_path / "t.duckdb")
    yield c
    c.close()


def add_day(con, d, arcs=(), villain=None, signals=(), spiral=False, breakthrough=None):
    con.execute("DELETE FROM gold_daily_metrics WHERE story_date = ?", [d])
    con.execute("INSERT INTO gold_daily_metrics VALUES (?, '{}', 100, ?)", [d, datetime(2026, 1, 1)])
    for t in ("silver_focus_arcs", "silver_cast_appearances", "silver_story_beats", "silver_work_items"):
        con.execute(f"DELETE FROM {t} WHERE story_date = ?", [d])
    for i, (hh, minutes) in enumerate(arcs):
        s = datetime(d.year, d.month, d.day, hh)
        con.execute("INSERT INTO silver_focus_arcs VALUES (?,?,?,?,?,?,?,?,?)", [f"{d}-{i}", d, "dev", s, s, "code.exe", 3, minutes * 60, 3])
    if villain:
        con.execute("INSERT INTO silver_cast_appearances VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    [d, "domain:youtube.com", "domain", "youtube.com", "YouTube", villain, 600, 5, 5, None, None, ""])
    beats = []
    if spiral:
        beats.append(("spiral", "15:00", 1800, ["domain:youtube.com"]))
    if breakthrough:
        beats.append(("breakthrough", breakthrough, 60, []))
    for i, (typ, t, dur, cids) in enumerate(beats):
        con.execute("INSERT INTO silver_story_beats VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    [f"{d}-{typ}", d, typ, i, None, None, dur, t, t, "[]", "[]", "[]", json.dumps(cids), "", 50])
    for i, (name, t) in enumerate(signals):
        con.execute("INSERT INTO silver_work_items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    [d, f"signal:{i}", "signal", name, None, None, 0, 1, t, t, None, "[]", "{}"])


def day(n):
    from datetime import timedelta

    return MON + timedelta(days=n)


def test_no_boss_with_less_than_two_days_of_data(con):
    add_day(con, day(0), arcs=[(9, 60)], villain="villain")
    assert boss.for_day(con, cfg, day(0)) is None


def test_boss_hp_from_the_weeks_facts(con):
    add_day(con, day(0), arcs=[(9, 60)], villain="villain")  # 10
    add_day(con, day(1), arcs=[(9, 30)], villain="villain", signals=[("push", "17:00")], breakthrough="14:00")  # 5 + 20
    st = boss.for_day(con, cfg, day(1))
    assert st["boss"]["name"] == "YouTube" and st["hp"] == 100 - 10 - 25
    assert [(x["kind"], x["time"], x["hp"]) for x in st["today"]["lines"]] == [("hit", "09:00", 5), ("bonus", "14:00", 10), ("bonus", "17:00", 10)]
    assert st["result"] is None


def test_spiral_with_the_boss_as_villain_heals(con):
    add_day(con, day(0), arcs=[(9, 120)], villain="villain")  # 20
    add_day(con, day(1), villain="villain", spiral=True)
    st = boss.for_day(con, cfg, day(1))
    assert st["hp"] == 85 and st["today"]["lines"][0]["kind"] == "heal"


def test_rebuilding_a_day_does_not_double_count(con):
    add_day(con, day(0), arcs=[(9, 60)], villain="villain")
    add_day(con, day(1), arcs=[(9, 60)], villain="villain")
    a = boss.for_day(con, cfg, day(1))
    add_day(con, day(1), arcs=[(9, 60)], villain="villain")  # the day built again
    assert boss.for_day(con, cfg, day(1)) == a == boss.for_day(con, cfg, day(1))
    assert a["hp"] == 80


def test_the_week_ends_on_sunday_and_the_next_week_starts_fresh(con):
    add_day(con, day(0), arcs=[(9, 240)], villain="villain")  # 40
    add_day(con, day(1), arcs=[(9, 240)], villain="villain")
    add_day(con, day(2), arcs=[(9, 240)], villain="villain")  # 100 -> 0 on day 3 (40+40+40 = 120)
    mid = boss.for_day(con, cfg, day(2))
    assert mid["hp"] == 0 and mid["result"] == "won"
    add_day(con, day(6), arcs=[(9, 30)], villain="villain")  # Sunday: the result shows
    assert boss.for_day(con, cfg, day(6))["result"] == "won"
    # Monday: a new week, no boss yet, last week's result still shows (once)
    add_day(con, day(7), arcs=[(9, 600)], villain="villain")
    nxt = boss.for_day(con, cfg, day(7))
    assert nxt["week_start"] == MON.isoformat() and nxt["result"] == "won"
    # Tuesday: the new week has 2 days; Monday's damage counts only for the new week
    add_day(con, day(8), arcs=[(9, 60)], villain="villain")
    st = boss.for_day(con, cfg, day(8))
    assert st["week_start"] == day(7).isoformat() and st["hp"] == 100 - 40 - 10 and st["result"] is None


def test_fled_when_the_week_ends_with_hp_left(con):
    add_day(con, day(0), arcs=[(9, 60)], villain="villain")
    add_day(con, day(6), arcs=[(9, 60)], villain="villain")
    st = boss.for_day(con, cfg, day(6))
    assert st["result"] == "fled" and st["hp"] == 80


def test_boss_is_last_weeks_most_appearing_villain(con):
    prev = day(-7)
    add_day(con, prev, villain="villain")
    add_day(con, day(0), arcs=[(9, 60)])
    add_day(con, day(1), arcs=[(9, 60)])
    assert boss.for_day(con, cfg, day(1))["boss"]["name"] == "YouTube"


def test_settings_toggle_defaults_on():
    assert boss.enabled(Config()) and not boss.enabled(Config(boss={"enabled": False}))
