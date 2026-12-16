"""Sleep and steps from Health Connect: inbox -> bronze/silver/gold -> what the storyteller
hears, pause, the setting, and nothing on shareable text."""

import json
from datetime import date, datetime, timedelta, timezone

from pipestory import db
from pipestory.config import Config, Paths
from pipestory.narrator.engine import build_input, system_prompt
from pipestory.narrator.facts import check_episode
from pipestory.run import run
from pipestory.story import fmt_dur

D = date(2026, 11, 27)
PHONE = "android-00000000000000bb"


def ms(hm: str, day: int = 27) -> int:
    """Local +07:00 wall clock -> epoch ms."""
    h, m = map(int, hm.split(":"))
    return int((datetime(2026, 11, day, h, m, tzinfo=timezone.utc) - timedelta(hours=7)).timestamp() * 1000)


def sleep(hid, start, end, received=1):
    return {"v": 1, "type": "sleep", "id": hid, "device_id": PHONE, "start_ms": start, "end_ms": end, "received_ms": received}


def steps(hid, hour, count, received=1):
    return {"v": 1, "type": "steps", "id": hid, "device_id": PHONE, "start_ms": ms(hour), "end_ms": ms(hour) + 3_600_000,
            "count": count, "received_ms": received}


def inbox(home, rows):
    d = home / "inbox" / "android" / PHONE
    d.mkdir(parents=True, exist_ok=True)
    for r in rows:
        day = datetime.fromtimestamp(r["start_ms"] / 1000, timezone.utc).date()
        with (d / f"health-{day}.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(r) + "\n")


def turn_on(home):
    toml = home / "pipestory.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + "\n[health]\nphone = true\n", encoding="utf-8")


def fixture_day(home):
    inbox(home, [
        sleep("s1", ms("03:00"), ms("06:00")),
        sleep("s1", ms("03:00"), ms("09:00"), received=2),  # sent again, longer: the latest wins
        sleep("s2", ms("05:00"), ms("08:00")),  # a watch and a phone saw the same night
        sleep("nap", ms("14:00"), ms("14:40")),
        steps("h1", "10:00", 100),
        steps("h1", "10:00", 400, received=2),  # the hour grew
        steps("h2", "17:00", 1600),
        steps("yesterday", "02:00", 999),  # before day_start: the 26th's
    ])


def inp_for(home):
    con = db.connect(Paths(home).db)
    try:
        return build_input(con, Config.load(home), D, "roast", 1, home)
    finally:
        con.close()


def build(home):
    assert run(home, D, force=True, episode=False, log=lambda *a: None) == 0
    return inp_for(home)


def test_off_by_default(home):
    fixture_day(home)
    inp = build(home)
    assert "health" not in inp
    assert "Sleep and steps" not in system_prompt("roast")[0]


def test_story_facts_and_turning_off(home):
    fixture_day(home)
    turn_on(home)
    inp = build(home)
    assert inp["health"] == {
        "slept_from": "03:00", "woke_at": "09:00", "slept": fmt_dur(6 * 3600),
        "steps": 2000, "steps_burst": {"from": "17:00", "to": "18:00", "steps": 1600},
    }
    assert "Celebrate, don't shame" in system_prompt("roast", health=True)[0]
    # turned off again: gone from the story at once, and from the database on the next build
    toml = home / "pipestory.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace("phone = true", "phone = false"), encoding="utf-8")
    assert "health" not in inp_for(home)
    assert "health" not in build(home)


def test_pause_drops_what_it_touches(home):
    fixture_day(home)
    turn_on(home)
    (home / "pause_log.jsonl").write_text(
        json.dumps({"target": "phone", "action": "pause", "at_ms": ms("08:30"), "until_ms": ms("10:30")}) + "\n", encoding="utf-8")
    h = build(home)["health"]
    assert h["steps"] == 1600, "the paused hour is dropped"
    assert (h["slept_from"], h["woke_at"]) == ("05:00", "08:00"), "the session cut by the pause is dropped whole"


def test_never_on_title_or_tagline(home):
    fixture_day(home)
    turn_on(home)
    inp = build(home)
    for bad in ({"title": "Bangun Jam Sembilan"}, {"title": "The 2,000 Club"}, {"tagline": "He slept. Barely."}):
        assert any("posters and reels" in e for e in check_episode(bad, inp)), bad
    assert not any("posters and reels" in e for e in check_episode({"title": "The Partition Fix"}, inp))
