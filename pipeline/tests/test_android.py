"""Android companion source: inbox -> bronze (source=android) -> a separate device in
silver -> phone block in gold -> beats/cast/narrator input (docs/ANDROID_COMPANION.md §8)."""

import json
from datetime import date, datetime, timedelta

import pytest

from pipestory import db
from pipestory.config import Config, Paths
from pipestory.narrator.engine import build_input, system_prompt, user_message
from pipestory.run import run
from pipestory.simulate import PHONE_DEVICE, check_day, chrome_dir, simulate
from pipestory.sources import android
from pipestory.sources.android import display_name, event_id, is_package, write_events

D = date(2026, 11, 27)
DEV = "android-00000000000000aa"


def utc(hm: str, day: int = 27) -> datetime:
    """Local +07:00 wall clock of the fixture day -> naive UTC."""
    h, m = map(int, hm.split(":"))
    return datetime(2026, 11, day, h, m) - timedelta(hours=7)


def q(home, sql, params=()):
    con = db.connect(Paths(home).db, read_only=True)
    try:
        return con.execute(sql, list(params)).fetchall()
    finally:
        con.close()


def metrics(home):
    return json.loads(q(home, "SELECT metrics_json FROM gold_daily_metrics WHERE story_date = ?", [D])[0][0])


def test_package_names():
    assert is_package("com.instagram.android") and is_package("org.telegram.messenger")
    assert not is_package("Code.exe") and not is_package("Microsoft.Photos.exe") and not is_package("chrome.exe")
    assert not is_package("build-01.corp.acme.local") and not is_package("instagram")
    assert display_name("com.instagram.android") == "Instagram"
    assert display_name("com.example.weatherpro") == "Example"  # readable fallback, never the raw package


def test_ingest_dedupes_drops_and_keeps_pc_totals(home):
    run(home, D, episode=False, log=lambda *a: None)
    before = metrics(home)["totals"]
    sessions = [
        (utc("20:00"), utc("20:30"), "com.instagram.android", "Instagram"),
        (utc("20:31"), utc("20:45"), "com.zhiliaoapp.musically", "TikTok"),
        (utc("20:46"), utc("20:50"), "com.google.android.apps.nexuslauncher", "Pixel Launcher"),  # never a character
        (utc("20:50"), utc("20:55"), "com.kunzisoft.keepass.free", "KeePassDX"),  # denylisted below
        (utc("21:00"), datetime(2026, 11, 27, 14, 0, 2), "com.whatsapp", "WhatsApp"),  # 2 s: too short
    ]
    write_events(home, DEV, sessions, batch_id="b1")
    write_events(home, DEV, sessions, batch_id="b1-retry")  # a retried upload
    with (home / "inbox" / "android" / DEV / "usage-2026-11-27.jsonl").open("a", encoding="utf-8") as f:
        f.write("not json\n")
        f.write(json.dumps({"device_id": "android-zz", "package": "com.x.y", "start_ms": 1, "end_ms": 2}) + "\n")
    toml = home / "pipestory.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace('"KeePass*.exe"]', '"KeePass*.exe", "com.kunzisoft.keepass*"]'), encoding="utf-8")
    cfg = Config.load(home)
    events, bad, files = android.read_events(home, cfg, D)
    assert len(events) == 5 and bad == 2 and files == [f"{DEV}/usage-2026-11-27.jsonl"]
    assert run(home, D, force=True, episode=False, log=lambda *a: None) == 0
    rows = q(home, "SELECT app_key, source, window_title, state FROM bronze_window_segments WHERE device_id = ? ORDER BY start_utc", [DEV])
    assert [r[0] for r in rows] == ["com.instagram.android", "com.zhiliaoapp.musically"]
    assert all(r[1] == "android" and r[2] is None and r[3] == "active" for r in rows)
    m = metrics(home)
    assert m["totals"] == before, "phone time never changes the PC totals"
    assert m["phone"]["phone_sec"] >= 44 * 60 and m["phone"]["top_apps"][0]["display_name"] == "Instagram"
    assert m["phone_strip"] and m["sources"]["android_sessions"] == len(rows)
    assert q(home, "SELECT kind FROM dim_device WHERE device_id = ?", [DEV]) == [("android",)]
    assert q(home, "SELECT display_name, category FROM dim_app WHERE app_key = 'com.zhiliaoapp.musically'") == [("TikTok", "phone")]
    assert q(home, "SELECT count(*) FROM silver_focus_arcs WHERE device_id = ?", [DEV]) == [(0,)], "focus arcs stay PC-only"


def test_labels_are_scrubbed_and_reach_the_prompt_as_names(home):
    write_events(home, DEV, [
        (utc("05:00"), utc("05:30"), "com.example.notes", "Notes dina.prasetyo@example.com"),
        (utc("05:31"), utc("05:50"), "com.instagram.android", "Insta from 10.20.30.40"),  # built-in name wins
    ])
    assert run(home, D, episode=False, log=lambda *a: None) == 0
    assert q(home, "SELECT label FROM dim_android_app WHERE package = 'com.example.notes'") == [("Notes [email]",)]
    con = db.connect(Paths(home).db)
    try:
        inp = build_input(con, Config.load(home), D, "noir", 1)
    finally:
        con.close()
    names = [a["name"] for a in inp["day"]["phone_top_apps"]]
    assert names == ["Notes [email]", "Instagram"]
    prompt = system_prompt("noir")[0] + user_message(inp)
    assert "dina.prasetyo" not in prompt and "10.20.30.40" not in prompt and "com.example.notes" not in prompt.split("INPUT:", 1)[1].split('"cast"')[0]


def test_session_across_the_day_boundary_is_cut(home):
    # 03:30 -> 04:30 local on the 28th: half belongs to the 27th, half to the 28th
    write_events(home, DEV, [(utc("03:30", 28), utc("04:30", 28), "com.google.android.youtube", "YouTube")])
    assert run(home, D, episode=False, log=lambda *a: None) == 0
    assert q(home, "SELECT duration_sec FROM silver_activity_timeline WHERE device_id = ?", [DEV]) == [(1800,)]


def test_event_id_is_stable():
    assert event_id(DEV, "com.whatsapp", 1764248400000) == event_id(DEV, "com.whatsapp", 1764248400000)
    assert event_id(DEV, "com.whatsapp", 1764248400000) != event_id(DEV, "com.whatsapp", 1764248400001)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_phone_evening_scroll(tmp_path, monkeypatch, seed):
    home = tmp_path / "PipeStory"
    monkeypatch.setenv("PIPESTORY_HOME", str(home))
    man = simulate(home, "phone-evening-scroll", D, seed=seed)
    monkeypatch.setenv("PIPESTORY_CHROME_USER_DATA", str(chrome_dir(home)))
    assert run(home, D, log=lambda *a: None) == 0
    con = db.connect(Paths(home).db)
    try:
        assert check_day(con, man) == []
        cast = {c["role"]: c for c in json.loads(con.execute("SELECT episode_json FROM gold_episodes").fetchone()[0])["cast"]}
        inp = build_input(con, Config.load(home), D, "coach", 1)
    finally:
        con.close()
    assert cast["temptation"]["name"] in ("TikTok", "YouTube", "Instagram")
    assert cast["sidekick"]["name"] == "VS Code", "a phone app is never the sidekick"
    tempt = next(c for c in inp["cast"] if c["role"] == "temptation")
    assert tempt["device"] == "phone"
    pc = next(b for b in inp["beats"] if b["type"] == "post_credits")
    assert any(a.endswith("(phone)") for a in pc["apps"])
    # simulating the same day again replaces that day's phone sessions instead of doubling them
    simulate(home, "phone-evening-scroll", D, seed=seed)
    lines = (home / "inbox" / "android" / PHONE_DEVICE).glob("usage-*.jsonl")
    assert sum(len(p.read_text(encoding="utf-8").splitlines()) for p in lines) == man["phone_sessions"]
