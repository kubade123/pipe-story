"""0.17: daily nudge, search over all episodes, "a month / a year ago today"."""

import json
from datetime import date, datetime

import pytest

from pipestory import lookback, morning, nudge, notes, search, settings
from pipestory.cli import main
from pipestory.config import Paths
from pipestory.narrator import notify
from pipestory.simulate import simulate

D = date(2026, 11, 27)


def utc(s):
    return datetime.fromisoformat(s)


@pytest.fixture
def sim_home(tmp_path, monkeypatch):
    h = tmp_path / "PipeStory"
    monkeypatch.setenv("PIPESTORY_HOME", str(h))
    return h


def test_nudge_defaults_and_validation():
    assert settings.defaults()["app"]["nudge"] is True and settings.defaults()["app"]["nudge_time"] == "21:00"


def test_nudge_waits_builds_once_and_leaves_the_day_to_the_morning_build(sim_home, monkeypatch):
    simulate(sim_home, "normal-workday", D, 1)  # tz +07:00
    shown = []
    monkeypatch.setattr(notify, "nudge_toast", lambda cfg, d, log, home=None: shown.append(d) or True)
    # 20:00 local on the 27th = 13:00 UTC: not yet
    a = nudge.decide(sim_home, utc("2026-11-27T13:00:00"))
    assert a["action"] == "not_due" and a["nudge_time"] == "21:00" and 3500 <= a["next_check_sec"] <= 3610
    # 21:30 local: build (no episode yet), notify once
    res = nudge.nudge(sim_home, utc("2026-11-27T14:30:00"), log=lambda *x: None)
    assert res["action"] == "sent_now" and res["built"] and shown == [D]
    assert Paths(sim_home).episodes.joinpath(f"{D}.json").exists()
    assert nudge.nudge(sim_home, utc("2026-11-27T15:30:00"), log=lambda *x: None)["action"] == "sent"
    assert shown == [D]
    # the morning build redoes the half-day episode with the whole day, once
    assert nudge.is_partial(sim_home, D)
    assert morning.decide(sim_home, utc("2026-11-28T02:00:00"))["action"] == "build"
    res = morning.morning(sim_home, utc("2026-11-28T02:00:00"), log=lambda *x: None, toast=False)
    assert res["action"] == "built" and not nudge.is_partial(sim_home, D)
    assert morning.decide(sim_home, utc("2026-11-28T03:00:00"))["action"] == "exists"


def test_nudge_off_and_no_data(sim_home):
    simulate(sim_home, "normal-workday", D, 1)
    toml = sim_home / "pipestory.toml"
    # a day with nothing recorded: no nudge
    assert nudge.decide(sim_home, utc("2026-11-30T15:00:00"))["action"] == "no_data"
    toml.write_text(toml.read_text(encoding="utf-8") + '\n[app]\nnudge = false\n', encoding="utf-8")
    assert nudge.decide(sim_home, utc("2026-11-27T15:00:00"))["action"] == "off"


def test_cli_nudge_json(sim_home, capsys):
    simulate(sim_home, "quiet-day", D, 1)
    assert main(["nudge", "--json", "--no-toast", "--now", "2026-11-27T15:00:00Z"]) == 0
    ans = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert ans["action"] == "sent_now" and ans["date"] == "2026-11-27"


def _episode(home, d, title, text="Quiet.", apps=("Chrome",)):
    p = Paths(home).episodes
    p.mkdir(parents=True, exist_ok=True)
    (p / f"{d}.json").write_text(json.dumps({
        "story_date": d, "episode_no": 1, "title": title, "dek": "dek", "hook": "", "voice": "roast",
        "acts": [{"beat_id": "b", "kicker": "k", "heading": "Act", "paragraphs": [text]}],
        "top_apps": [{"name": a, "time": "1h"} for a in apps], "cast": [],
    }), encoding="utf-8")


def test_search_finds_title_story_app_caption_note(tmp_path):
    h = tmp_path
    _episode(h, "2026-11-01", "The Reddit spiral", "Then the Postgres migration finally ran.", ("Slack", "VS Code"))
    _episode(h, "2026-11-02", "Calm", "Nothing at all.")
    mine = h / "media" / "2026-11-02" / "mine"
    mine.mkdir(parents=True)
    (mine / "mine.json").write_text(json.dumps({"photos": [{"photo_id": "mine-0123456789ab", "file": "mine-0123456789ab.jpg", "caption": "Sunset over the harbour"}]}), encoding="utf-8")
    nd = h / "media" / "2026-11-02"
    stem = "note-20261102T100000Z-a1b2c3d4"
    (nd / f"{stem}.json").write_text(json.dumps({"v": 1, "note_id": "x-" + stem, "device_id": "d", "source": "windows", "kind": "voice", "recorded_utc": "2026-11-02T10:00:00Z",
                                                  "story_date": "2026-11-02", "duration_sec": 5, "audio": stem + ".webm"}), encoding="utf-8")
    (nd / f"{stem}.transcript.json").write_text(json.dumps({"text": "remember to call the plumber", "language": "en"}), encoding="utf-8")

    def kinds(q):
        return {r["date"]: r["kind"] for r in search.search(h, q)["results"]}

    assert kinds("reddit") == {"2026-11-01": "title"}
    assert kinds("POSTGRES migration") == {"2026-11-01": "story"}
    assert kinds("vs code") == {"2026-11-01": "app"}
    assert kinds("harbour") == {"2026-11-02": "caption"}
    assert kinds("plumber") == {"2026-11-02": "note"}
    assert kinds("plumber reddit") == {}  # every word must match
    assert kinds("   ") == {}
    r = search.search(h, "postgres")["results"][0]
    assert "Postgres" in r["snippet"] and r["title"] == "The Reddit spiral" and r["date"] == "2026-11-01"


def test_snippet_is_short_and_around_the_match():
    text = "word " * 100 + "needle " + "word " * 100
    s = search.snippet(text, ["needle"])
    assert "needle" in s and len(s) < 200 and s.startswith("…") and s.endswith("…")


def test_ago_today(tmp_path):
    for d in ("2026-10-28", "2025-11-28", "2024-11-28", "2026-10-15"):
        _episode(tmp_path, d, f"T {d}")
    got = [(x["kind"], x["n"], x["date"]) for x in lookback.ago_today(tmp_path, date(2026, 11, 28))]
    assert got == [("month", 1, "2026-10-28"), ("year", 1, "2025-11-28"), ("year", 2, "2024-11-28")]
    assert lookback.ago_today(tmp_path, date(2026, 3, 31)) == []  # no 31 February
    assert main(["lookback", "agotoday", "--date", "2026-11-28"]) == 0
