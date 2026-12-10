"""0.16 Pause for PC + phone: what was recorded inside a paused window never reaches
bronze (Chrome visits read later, phone sessions and songs from an older phone)."""

import json
from datetime import date, datetime, timedelta, timezone

from chrome_fixture import local, make_user_data

from pipestory import db, pause
from pipestory.config import Config
from pipestory.ingest import ingest_chrome
from pipestory.sources import android


def ms(t: datetime) -> int:
    return int(t.replace(tzinfo=timezone.utc).timestamp() * 1000)


def log(home, *rows):
    with (home / "pause_log.jsonl").open("a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def test_windows_from_the_log():
    t0 = datetime(2026, 11, 27, 3, 0)
    rows = [
        {"target": "pc", "action": "pause", "at_ms": ms(t0), "until_ms": ms(t0 + timedelta(minutes=15))},
        # paused again before it ran out, until resumed; then resumed
        {"target": "pc", "action": "pause", "at_ms": ms(t0 + timedelta(minutes=60)), "until_ms": None},
        {"target": "pc", "action": "resume", "at_ms": ms(t0 + timedelta(minutes=90)), "until_ms": None},
        {"target": "phone", "action": "pause", "at_ms": ms(t0), "until_ms": None},
        {"target": "pc", "action": "nap", "at_ms": 1},
        {"garbage": True},
    ]
    assert pause.from_log(rows, "pc") == [
        (t0, t0 + timedelta(minutes=15)),
        (t0 + timedelta(minutes=60), t0 + timedelta(minutes=90)),
    ]
    # a "forever" pause that is still on covers everything after it
    assert pause.from_log(rows, "phone") == [(t0, pause.FOREVER)]
    wins = pause.from_log(rows, "pc")
    assert pause.inside(t0, wins) and not pause.inside(t0 + timedelta(minutes=15), wins)
    assert not pause.inside(t0 - timedelta(seconds=1), wins)
    assert pause.clip(t0 - timedelta(minutes=5), t0 + timedelta(minutes=70), wins) == [
        (t0 - timedelta(minutes=5), t0),
        (t0 + timedelta(minutes=15), t0 + timedelta(minutes=60)),
    ]
    assert pause.clip(t0 + timedelta(minutes=1), t0 + timedelta(minutes=2), wins) == []


def test_chrome_visits_while_paused_are_dropped(tmp_path):
    ud = make_user_data(tmp_path / "User Data")
    cfg = Config.from_dict({"timezone": "+07:00"})
    con = db.connect(tmp_path / "t.duckdb")
    d = date(2026, 11, 27)
    home = tmp_path / "home"
    home.mkdir()
    # 10:30-10:40 local paused from the tray (pause log)
    log(home, {"target": "pc", "action": "pause", "at_ms": ms(local(27, "10:30")), "until_ms": ms(local(27, "10:40"))})
    # 23:30 local paused "until I resume", recorded by the collector as a paused segment
    con.execute(
        "INSERT INTO bronze_window_segments VALUES (1, 'dev', 'windows', ?, ?, NULL, NULL, 'paused', ?, 'paused', 'x', ?)",
        [local(27, "23:30"), local(27, "23:59"), d, datetime(2026, 11, 28)],
    )
    r = ingest_chrome(con, cfg, ud, "dev", d, home)
    urls = [u for (u,) in con.execute("SELECT url FROM bronze_chrome_visits ORDER BY visit_utc").fetchall()]
    # 10:31 reddit, 10:33 HN, 10:34 example.org (other profile), 10:36 / 10:38 wikipedia: gone; 10:41 kept
    assert not any("reddit.com/r/dataengineering" in u or "ycombinator" in u or "wikipedia" in u or "example.org" in u for u in urls)
    assert any("watch" in u and "youtube" in u for u in urls)
    # 23:31 .. 23:52: gone (paused segment)
    assert not any("docs.python.org" in u or "duckdb.org" in u for u in urls)
    assert "paused=10" in r.message, r.message
    # without a home (old callers) only the collector's segments count
    r2 = ingest_chrome(con, cfg, ud, "dev", d)
    assert "paused=5" in r2.message, r2.message


def test_chrome_pause_on_now_from_the_pause_file(tmp_path):
    ud = make_user_data(tmp_path / "User Data")
    cfg = Config.from_dict({"timezone": "+07:00"})
    con = db.connect(tmp_path / "t.duckdb")
    d = date(2026, 11, 27)
    home = tmp_path / "home"
    home.mkdir()
    (home / "pause_until").write_text("forever", encoding="utf-8")
    # the last thing recorded before the pause ended at 23:00 local
    con.execute(
        "INSERT INTO bronze_window_segments VALUES (1, 'dev', 'windows', ?, ?, 'code.exe', 't', 'active', ?, 'x', 'x', ?)",
        [local(27, "22:00"), local(27, "23:00"), d, datetime(2026, 11, 28)],
    )
    ingest_chrome(con, cfg, ud, "dev", d, home)
    n_late = con.execute("SELECT count(*) FROM bronze_chrome_visits WHERE visit_utc >= ?", [local(27, "23:00")]).fetchone()[0]
    assert n_late == 0
    assert con.execute("SELECT count(*) FROM bronze_chrome_visits").fetchone()[0] > 0


def test_phone_usage_inside_a_phone_pause_is_cut(tmp_path):
    cfg = Config.from_dict({"timezone": "+07:00"})
    con = db.connect(tmp_path / "t.duckdb")
    home = tmp_path
    dev = "android-00000000000000aa"
    s = local(27, "20:00")
    android.write_events(home, dev, [(s, s + timedelta(minutes=60), "com.instagram.android", "Instagram"),
                                     (s + timedelta(hours=2), s + timedelta(hours=2, minutes=10), "com.whatsapp", "WhatsApp")])
    # phone paused 20:30 local until resumed at 22:05 (the phone did not know: an old app)
    log(home, {"target": "phone", "action": "pause", "at_ms": ms(s + timedelta(minutes=30)), "until_ms": None},
        {"target": "phone", "action": "resume", "at_ms": ms(s + timedelta(hours=2, minutes=5)), "until_ms": None},
        {"target": "pc", "action": "pause", "at_ms": ms(s), "until_ms": None})
    from pipestory.scrub import Scrubber

    r = android.ingest_android(con, cfg, home, Scrubber([]), date(2026, 11, 27))
    rows = con.execute("SELECT app_key, start_utc, end_utc FROM bronze_window_segments WHERE source = 'android' ORDER BY start_utc").fetchall()
    assert rows == [
        ("com.instagram.android", s, s + timedelta(minutes=30)),
        ("com.whatsapp", s + timedelta(hours=2, minutes=5), s + timedelta(hours=2, minutes=10)),
    ]
    assert "paused_cut=2" in r.message
