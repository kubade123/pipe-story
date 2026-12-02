"""0.17: several episodes a day (parts), "Build new episode" and the evening remainder."""

import json
from datetime import date, datetime

import duckdb
import pytest

from pipestory import db, morning, parts
from pipestory.cli import main
from pipestory.config import Config, Paths
from pipestory.simulate import simulate

D = date(2026, 11, 27)  # simulated tz +07:00, day start 04:00


def utc(s: str) -> datetime:
    return datetime.fromisoformat(s)


@pytest.fixture
def sim_home(tmp_path, monkeypatch):
    h = tmp_path / "PipeStory"
    monkeypatch.setenv("PIPESTORY_HOME", str(h))
    simulate(h, "normal-workday", D, 1)
    return h


def index(home):
    return json.loads((Paths(home).episodes / "index.json").read_text(encoding="utf-8"))["episodes"]


def test_ids_round_trip():
    assert parts.episode_id(D, 1) == "2026-11-27" and parts.episode_id("2026-11-27", 3) == "2026-11-27-p3"
    assert parts.parse_id("2026-11-27") == (D, 1) and parts.parse_id("2026-11-27-p2") == (D, 2)
    for bad in ("2026-11-27-p1", "2026-11-27-p", "../x", "2026-11-27.2"):
        with pytest.raises(ValueError):
            parts.parse_id(bad)


def test_old_table_migrates_to_part_one(tmp_path):
    p = tmp_path / "old.duckdb"
    con = duckdb.connect(str(p))
    con.execute("""CREATE TABLE gold_episodes (story_date DATE, mode VARCHAR DEFAULT 'story', episode_no INTEGER, title VARCHAR, voice VARCHAR,
        episode_json JSON, episode_markdown VARCHAR, validation_status VARCHAR, validation_notes JSON, provider VARCHAR, model VARCHAR,
        prompt_version VARCHAR, input_hash VARCHAR, markdown_path VARCHAR, user_rating INTEGER, starred BOOLEAN, generated_at TIMESTAMP,
        PRIMARY KEY (story_date, mode))""")
    con.execute("INSERT INTO gold_episodes (story_date, mode, episode_no, title) VALUES ('2026-11-27', 'story', 1, 'A')")
    con.close()
    c = db.connect(p)
    assert c.execute("SELECT title, part, window_start_utc FROM gold_episodes").fetchall() == [("A", 1, None)]
    c.execute("INSERT INTO gold_episodes (story_date, mode, episode_no, part) VALUES ('2026-11-27', 'story', 2, 2)")
    with pytest.raises(duckdb.ConstraintException):
        c.execute("INSERT INTO gold_episodes (story_date, mode, episode_no, part) VALUES ('2026-11-27', 'story', 3, 2)")
    c.close()
    db.connect(p).close()  # migrating twice is a no-op


def test_build_new_too_little_then_parts_then_the_evening(sim_home):
    from pipestory.newepisode import build_new

    quiet = lambda *x: None  # noqa: E731
    # 04:30 local: nothing yet -> no filler episode, nothing stored
    r = build_new(sim_home, utc("2026-11-26T21:30:00"), log=quiet)
    assert r["action"] == "too_little" and r["minutes"] < 10
    assert not (Paths(sim_home).episodes / "index.json").exists()
    # 12:00 local: the morning's episode (part 1 keeps the plain-date id)
    r = build_new(sim_home, utc("2026-11-27T05:00:00"), log=quiet)
    assert r["action"] == "built" and r["id"] == "2026-11-27" and r["part"] == 1 and r["episode_no"] == 1
    # five minutes later: still nothing new
    r = build_new(sim_home, utc("2026-11-27T05:05:00"), log=quiet)
    assert r["action"] == "too_little"
    # 16:00 local: the afternoon is part 2 and starts where part 1 stopped
    r = build_new(sim_home, utc("2026-11-27T09:00:00"), log=quiet)
    assert r["action"] == "built" and r["id"] == "2026-11-27-p2" and r["episode_no"] == 2 and r["window"] == "12:00-16:00"
    ix = index(sim_home)
    assert [(e["id"], e["part"], e["parts"], e["episode_no"]) for e in ix] == [("2026-11-27-p2", 2, 2, 2), ("2026-11-27", 1, 2, 1)]
    assert ix[0]["file"] == "2026-11-27-p2.json" and (Paths(sim_home).episodes / "2026-11-27-p2.json").exists()
    p2 = json.loads((Paths(sim_home).episodes / "2026-11-27-p2.json").read_text(encoding="utf-8"))
    p1 = json.loads((Paths(sim_home).episodes / "2026-11-27.json").read_text(encoding="utf-8"))
    ids1 = {b["beat_id"] for b in p1["beats"]}
    assert ids1 and not ids1 & {b["beat_id"] for b in p2["beats"]}  # a beat belongs to one episode
    # the next morning: the day is still open, the rest of the day is built as part 3 (or closed when too little)
    a = morning.decide(sim_home, utc("2026-11-28T03:00:00"))
    assert a["action"] == "build"
    res = morning.morning(sim_home, utc("2026-11-28T03:00:00"), log=quiet, toast=False)
    assert res["action"] == "built"
    ix = index(sim_home)
    assert len({e["id"] for e in ix}) == len(ix) and all(e["story_date"] == "2026-11-27" for e in ix)
    assert morning.decide(sim_home, utc("2026-11-28T04:00:00"))["action"] == "exists"  # idempotent


def test_regenerate_one_part_keeps_the_others(sim_home):
    from pipestory.newepisode import build_new
    from pipestory.narrator.engine import build_episode

    quiet = lambda *x: None  # noqa: E731
    build_new(sim_home, utc("2026-11-27T05:00:00"), log=quiet)
    build_new(sim_home, utc("2026-11-27T09:00:00"), log=quiet)
    res = build_episode(sim_home, D, voice="noir", part=2, log=quiet, toast=False)
    assert res.doc["voice"] == "noir" and res.doc["episode_id"] == "2026-11-27-p2" and res.doc["window_label"] == "12:00-16:00"
    con = db.connect(Paths(sim_home).db, read_only=True)
    assert con.execute("SELECT part, voice FROM gold_episodes WHERE mode = 'story' ORDER BY part").fetchall()[0][1] != "noir"
    con.close()


def test_cli_new_episode_json(sim_home, capsys):
    assert main(["new-episode", "--json", "--now", "2026-11-27T05:00:00Z", "--no-toast"]) == 0
    ans = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert ans["action"] == "built" and ans["id"] == "2026-11-27"
    assert main(["new-episode", "--json", "--now", "2026-11-27T05:02:00Z", "--no-toast"]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["action"] == "too_little"
