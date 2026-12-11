"""M3: morning trigger decisions, generated snapshot cards (favicons, app icons),
toast sender, [app] settings."""

import json
import sqlite3
import sys
from datetime import date, datetime

import pytest

from pipestory import buildfail, db, images, morning, settings
from pipestory.cli import main
from pipestory.config import Config, Paths
from pipestory.narrator import notify
from pipestory.run import run
from pipestory.simulate import chrome_dir, simulate

D = date(2026, 11, 27)


def utc(s: str) -> datetime:
    return datetime.fromisoformat(s)


@pytest.fixture
def sim_home(tmp_path, monkeypatch):
    h = tmp_path / "PipeStory"
    monkeypatch.setenv("PIPESTORY_HOME", str(h))
    return h


# ------------------------------------------------------------ morning --


def test_morning_not_setup(tmp_path):
    assert morning.decide(tmp_path)["action"] == "not_setup"


def test_morning_decisions_through_the_day(sim_home):
    simulate(sim_home, "normal-workday", D, 1)  # writes pipestory.toml (+07:00, 04:00) and the spool for D
    # 2026-11-28 07:00 local (00:00 UTC): before 08:30 -> not due, next check at 08:30
    a = morning.decide(sim_home, utc("2026-11-28T00:00:00"))
    assert a["action"] == "not_due" and a["date"] == "2026-11-27"
    assert 90 * 60 <= a["next_check_sec"] <= 90 * 60 + 10
    # 02:00 local on the 28th belongs to story day 27: D-1 is the 26th, which has no data
    a = morning.decide(sim_home, utc("2026-11-27T19:00:00"))
    assert a["date"] == "2026-11-26" and a["action"] == "no_data"
    # 09:00 local: due and missing -> build
    a = morning.decide(sim_home, utc("2026-11-28T02:00:00"))
    assert a["action"] == "build" and a["due_local"] == "2026-11-28 08:30"
    # the build itself (fake LLM), then idempotent
    res = morning.morning(sim_home, utc("2026-11-28T02:00:00"), log=lambda *x: None, toast=False)
    assert res["action"] == "built" and res["episode_no"] == 1 and res["title"]
    again = morning.morning(sim_home, utc("2026-11-28T05:00:00"), log=lambda *x: None, toast=False)
    assert again["action"] == "exists"
    # next check: tomorrow's 08:30 (2026-11-29 08:30 local = 01:30 UTC)
    assert again["next_check_sec"] == pytest.approx(int((utc("2026-11-29T01:30:00") - utc("2026-11-28T05:00:00")).total_seconds()) + 5)


def test_morning_time_from_settings_and_never_before_day_end(sim_home):
    simulate(sim_home, "normal-workday", D, 1)
    toml = sim_home / "pipestory.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + '\n[app]\nmorning_time = "03:00"\n', encoding="utf-8")
    cfg = Config.load(sim_home)
    # 03:00 is before the 04:00 day start: the day is not over yet, so 04:00
    assert morning.due_at(cfg, D) == datetime(2026, 11, 28, 4, 0)
    toml.write_text(toml.read_text(encoding="utf-8").replace('"03:00"', '"07:15"'), encoding="utf-8")
    assert morning.decide(sim_home, utc("2026-11-28T00:10:00"))["action"] == "not_due"  # 07:10 local
    assert morning.decide(sim_home, utc("2026-11-28T00:20:00"))["action"] == "build"  # 07:20 local


def test_cli_morning_json(sim_home, capsys):
    simulate(sim_home, "quiet-day", D, 1)
    assert main(["morning", "--json", "--now", "2026-11-28T03:00:00Z", "--no-toast"]) == 0
    ans = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert ans["action"] == "built" and ans["date"] == "2026-11-27"
    assert main(["morning", "--now", "2026-11-28T03:00:00Z"]) == 0
    assert "morning: exists (2026-11-27)" in capsys.readouterr().out


def test_morning_failure_records_why_and_waits_3_hours(sim_home, monkeypatch):
    simulate(sim_home, "normal-workday", D, 1)
    monkeypatch.setattr("pipestory.run.run", lambda *a, **k: 1)
    shown = []
    monkeypatch.setattr(notify, "failure_toast", lambda cfg, d, log: shown.append(d))
    res = morning.morning(sim_home, utc("2026-11-28T02:00:00"), log=lambda *x: None, delays=(), sleep=lambda s: None)
    assert res["action"] == "failed" and res["next_check_sec"] == morning.RETRY_SEC and shown == [D]
    assert buildfail.read(sim_home)["date"] == D.isoformat()


# -------------------------------------------------------------- cards --


def episode(home, d=D):
    return json.loads((Paths(home).episodes / f"{d}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("scenario,kinds", [
    ("rabbit-hole-morning", {"tabs", "focus", "away"}),
    ("fragmented", {"switch"}),
    ("late-night", {"moon"}),
    ("normal-workday", {"file", "away", "focus"}),
])
def test_cards_per_beat(sim_home, scenario, kinds):
    simulate(sim_home, scenario, D, 1)
    assert run(sim_home, D, force=True, log=lambda *a: None, chrome_dir=chrome_dir(sim_home), ep_opts={"toast": False}) == 0
    ep = episode(sim_home)
    photos = ep["photos"]
    beat_ids = {b["beat_id"] for b in ep["beats"]}
    assert photos and {p["beat_id"] for p in photos} <= beat_ids
    assert kinds <= {p["kind"] for p in photos}
    for p in photos:
        assert p["source"] == "card" and p["caption"] and len(p["caption"]) <= 60
    con = db.connect(Paths(sim_home).db, read_only=True)
    try:
        rows = con.execute("SELECT beat_id, shot_id, source FROM gold_story_photos WHERE story_date = ?", [D]).fetchall()
    finally:
        con.close()
    assert len(rows) == len(photos) and all(r[1] is None and r[2] == "card" for r in rows)


def test_tabs_card_uses_chromes_local_favicons(sim_home):
    simulate(sim_home, "rabbit-hole-morning", D, 1)
    run(sim_home, D, force=True, log=lambda *a: None, chrome_dir=chrome_dir(sim_home), ep_opts={"toast": False})
    tabs = next(p for p in episode(sim_home)["photos"] if p["kind"] == "tabs")
    icons = [line["icon"] for line in tabs["lines"]]
    assert icons and all(i and i.startswith("data:image/png;base64,") for i in icons)


def test_cards_never_reach_the_prompt(sim_home):
    simulate(sim_home, "rabbit-hole-morning", D, 1)
    run(sim_home, D, force=True, log=lambda *a: None, chrome_dir=chrome_dir(sim_home), ep_opts={"toast": False})
    payloads = list((sim_home / "logs" / "prompts").rglob("*-payload.json"))
    assert payloads
    for p in payloads:
        text = p.read_text(encoding="utf-8")
        assert "data:image" not in text and '"photos"' not in text  # (the prompt itself mentions owner_photos)


def test_app_icons_from_apps_json_cache(sim_home):
    simulate(sim_home, "normal-workday", D, 1)
    png = images.solid_png(32, (47, 111, 219))
    cache = sim_home / "icons" / "apps"
    cache.mkdir(parents=True)
    (cache / "code.exe.png").write_bytes(png)
    run(sim_home, D, force=True, log=lambda *a: None, chrome_dir=chrome_dir(sim_home), ep_opts={"toast": False})
    lines = [line for p in episode(sim_home)["photos"] for line in p["lines"] if line["label"] == "VS Code"]
    assert lines and all(line["icon"] == images.data_uri(png) for line in lines)


def test_favicon_reader_ignores_non_png_and_placeholders(tmp_path):
    from pipestory.snapshots import _read_favicon

    db_path = tmp_path / "Favicons"
    con = sqlite3.connect(db_path)
    con.executescript(
        "CREATE TABLE favicon_bitmaps(id INTEGER PRIMARY KEY, icon_id INTEGER, last_updated INTEGER DEFAULT 0, image_data BLOB, width INTEGER, height INTEGER);"
        "CREATE TABLE icon_mapping(id INTEGER PRIMARY KEY, page_url TEXT, icon_id INTEGER);"
    )
    con.execute("INSERT INTO favicon_bitmaps(icon_id, image_data, width, height) VALUES (1, ?, 16, 16)", (b"GIF89a....",))
    con.execute("INSERT INTO icon_mapping(page_url, icon_id) VALUES ('https://a.example/x', 1)")
    con.execute("INSERT INTO favicon_bitmaps(icon_id, image_data, width, height) VALUES (2, ?, 32, 32)", (images.solid_png(32, (1, 2, 3)),))
    con.execute("INSERT INTO icon_mapping(page_url, icon_id) VALUES ('https://www.b.example/y', 2)")
    con.commit()
    con.close()
    assert _read_favicon(db_path, "a.example") is None
    assert images.is_png(_read_favicon(db_path, "b.example"))


def test_png_encoder_round_trip():
    png = images.solid_png(4, (10, 20, 30))
    assert images.is_png(png) and png[12:16] == b"IHDR"
    with pytest.raises(ValueError):
        images.png_rgba(2, 2, b"\x00" * 3)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows icon API")
def test_exe_icon_on_windows():
    import os

    png = images.exe_icon_png(os.path.join(os.environ["SystemRoot"], "System32", "notepad.exe"))
    assert images.is_png(png) and len(png) > 100


def test_exe_icon_elsewhere_is_none(tmp_path):
    if sys.platform == "win32":
        pytest.skip("Windows has icons")
    assert images.exe_icon_png(str(tmp_path / "x.exe")) is None


# -------------------------------------------------------------- toast --


def test_toast_sender_is_pipestory_when_the_app_is_registered():
    assert notify.sender(True, True) == "app.pipestory.desktop"
    assert notify.sender(True, False) == notify.POWERSHELL_AUMID
    assert notify.sender(False, True) == notify.POWERSHELL_AUMID
    assert "CreateToastNotifier('app.pipestory.desktop')" in notify.powershell_script("<toast/>", notify.APP_AUMID)
    x = notify.failure_xml(D, "pipestory://health")
    assert 'launch="pipestory://health"' in x and "2026-11-27" in x


# ----------------------------------------------------------- settings --


def test_app_settings_defaults_validation_and_save(tmp_path):
    assert settings.defaults()["app"] == {"autostart": True, "morning_time": "08:30", "nudge": True, "nudge_time": "21:00", "autostart_asked": False}
    _, err = settings.validate({"app": {"morning_time": "8.30"}})
    assert err == {"app.morning_time": "Use a time like 08:30 (24-hour clock)."}
    v, err = settings.validate({"app": {"autostart": False, "morning_time": "07:05"}})
    assert not err and v["app"] == {"autostart": False, "morning_time": "07:05", "nudge": True, "nudge_time": "21:00", "autostart_asked": False}
    assert settings.save(tmp_path, {"app": {"autostart": False, "morning_time": "07:05"}})["ok"]
    text = (tmp_path / "pipestory.toml").read_text(encoding="utf-8")
    assert "[app]\nautostart = false\nmorning_time = \"07:05\"\nnudge = true\nnudge_time = \"21:00\"\nautostart_asked = false" in text
    assert Config.load(tmp_path).app == {"autostart": False, "morning_time": "07:05", "nudge": True, "nudge_time": "21:00", "autostart_asked": False}
    assert settings.show(tmp_path)["values"]["app"]["morning_time"] == "07:05"
