"""Google Calendar: the app's cache -> bronze/silver/gold -> what the storyteller hears;
pause, the never-recorded list, scrubbing, the setting, and nothing on shareable text."""

import json
from datetime import date, datetime, timedelta, timezone

from pipestory import calendar, db
from pipestory.config import Config, Paths
from pipestory.narrator.engine import build_input, system_prompt
from pipestory.narrator.facts import check_episode
from pipestory.run import run

D = date(2026, 11, 27)


def ms(hm: str, day: int = 27) -> int:
    """Local +07:00 wall clock -> epoch ms."""
    h, m = map(int, hm.split(":"))
    return int((datetime(2026, 11, day, h, m, tzinfo=timezone.utc) - timedelta(hours=7)).timestamp() * 1000)


def ev(title, start, end, people=0, day=27, **more):
    return {"title": title, "start_ms": ms(start, day), "end_ms": ms(end, day), "attendees": people, "type": "default"} | more


def fixture(home, extra: str = ""):
    events = {
        "a": ev("Sprint review https://meet.google.com/abc-defg-hij", "14:00", "15:00", 4, location="Room 2"),
        "b": ev("Call budi@example.com", "14:30", "15:30", 2),  # overlaps: meeting time counted once
        "c": ev("Deep work", "17:00", "18:30", type="focusTime"),
        "d": ev("Salary talk", "19:00", "19:30", 2),
        "e": ev("Paused thing", "08:00", "08:30"),
        "f": ev("Yesterday", "02:00", "03:00"),  # before day_start: the 26th's
        "g": {"title": "Offsite week", "all_day": True, "start_date": "2026-11-27", "end_date": "2026-11-28", "type": "default", "attendees": 0},
    }
    (home / "calendar").mkdir(exist_ok=True)
    (home / "calendar" / "events.json").write_text(json.dumps(
        {"v": 1, "from_ms": ms("00:00", 1), "calendars": {"me@example.com": {"events": events}, "team": {"events": {"a2": events["a"]}}}}), encoding="utf-8")
    toml = home / "pipestory.toml"
    text = toml.read_text(encoding="utf-8").replace("denylist_title_patterns = [", 'denylist_title_patterns = ["Salary", ')
    toml.write_text(text + f"\n[calendar]\non = true\n{extra}", encoding="utf-8")
    (home / "pause_log.jsonl").write_text(
        json.dumps({"target": "pc", "action": "pause", "at_ms": ms("08:10"), "until_ms": ms("08:20")}) + "\n", encoding="utf-8")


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
    fixture(home)
    toml = home / "pipestory.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace("on = true", "on = false"), encoding="utf-8")
    assert "calendar" not in build(home)
    assert "Calendar (INPUT" not in system_prompt("roast")[0]


def test_story_facts(home):
    fixture(home)
    c = build(home)["calendar"]
    assert [(e["start"], e["title"], e["kind"]) for e in c["events"]] == [
        ("14:00", "Sprint review [link]", "meeting"),
        ("14:30", "Call [email]", "meeting"),
        ("17:00", "Deep work", "block"),
    ]
    assert c["events"][0]["people"] == 4 and "location" not in c["events"][0], "location is off by default"
    assert (c["meetings"], c["meeting_time"], c["blocks"], c["block_time"]) == (2, "1h 30m", 1, "1h 30m")
    assert c["free_gaps"] == [{"from": "15:30", "to": "17:00", "length": "1h 30m"}]
    assert c["all_day"] == ["Offsite week"]
    assert "Celebrate, don't shame" in system_prompt("roast", calendar=True)[0]


def test_location_when_on_and_turning_off(home):
    fixture(home, "location = true\n")
    assert build(home)["calendar"]["events"][0]["location"] == "Room 2"
    toml = home / "pipestory.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace("on = true", "on = false"), encoding="utf-8")
    assert "calendar" not in inp_for(home), "gone from the story at once"
    build(home)
    con = db.connect(Paths(home).db)
    try:
        for t in ("bronze_calendar_events", "silver_calendar_events"):
            assert con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0, t
    finally:
        con.close()


def test_a_day_older_than_the_cache_keeps_its_events(home):
    fixture(home)
    build(home)
    (home / "calendar" / "events.json").write_text(json.dumps({"v": 1, "from_ms": ms("00:00", 29), "calendars": {}}), encoding="utf-8")
    assert len(build(home)["calendar"]["events"]) == 3


def test_never_on_title_or_tagline(home):
    fixture(home)
    inp = build(home)
    for bad in ({"title": "The Deep Work Saga"}, {"tagline": "One offsite week later."} | {"title": "Offsite week"}):
        assert any("calendar event" in e for e in check_episode(bad, inp)), bad
    assert not any("calendar event" in e for e in check_episode({"title": "The Partition Fix"}, inp))
    assert calendar.titles({}) == []
