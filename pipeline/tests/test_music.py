"""0.15 music: the episode's soundtrack (PRD §5.6). Classifier, silver merging, gold,
what the storyteller hears per setting, songs as facts, and the phone inbox format."""

import json
from datetime import date, datetime, timedelta

import pytest

from pipestory import db, music
from pipestory.config import Config, Paths
from pipestory.narrator.engine import build_episode, build_input, system_prompt, user_message
from pipestory.narrator.facts import check_episode, music_errors
from pipestory.run import run
from pipestory.sources import android

D = date(2026, 11, 27)
PHONE = "android-00000000000000bb"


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


def set_music(home, **kw):
    toml = home / "pipestory.toml"
    lines = ["", "[music]"] + [f"{k} = {json.dumps(v)}" for k, v in kw.items()]
    text = toml.read_text(encoding="utf-8").split("\n[music]")[0]
    toml.write_text(text + "\n".join(lines) + "\n", encoding="utf-8")


def sim_plays(home):
    """A morning soundtrack on the PC (Spotify + YouTube in Chrome) and a phone song."""
    music.write_pc_plays(home, "win-test000000001", D.isoformat(), [
        # Spotify while coding (08:00 local = beat 'setup' territory), paused 2 min in the middle
        (utc("08:05"), utc("08:09"), "Spotify.exe", "Spotify", "Spotify.exe", "Hati-Hati di Jalan", "Tulus", "Manusia", "music"),
        (utc("08:11"), utc("08:13"), "Spotify.exe", "Spotify", "Spotify.exe", "Hati-Hati di Jalan", "Tulus", "Manusia", "music"),
        (utc("08:13"), utc("08:17"), "Spotify.exe", "Spotify", "Spotify.exe", "22", "Taylor Swift", "Red", "music"),
        # a music video and a tutorial in Chrome
        (utc("09:02"), utc("09:06"), "Chrome", "Chrome", "chrome.exe", "Tulus - Interaksi (Official Music Video)", "Trinity Optima Production", "", None),
        (utc("09:10"), utc("09:30"), "Chrome", "Chrome", "chrome.exe", "Partition pruning in DuckDB - tutorial", "Data Channel", "", None),
        # too short to count
        (utc("09:40"), utc("09:40") + timedelta(seconds=12), "Spotify.exe", "Spotify", "Spotify.exe", "Skipped Song", "Band", "", "music"),
        # a denylisted title never stored
        (utc("09:45"), utc("09:50"), "Spotify.exe", "Spotify", "Spotify.exe", "Secret Mix", "DJ", "", "music"),
        # the same song again later: a second play of the same track
        (utc("11:00"), utc("11:04"), "Spotify.exe", "Spotify", "Spotify.exe", "Hati-Hati di Jalan", "Tulus", "Manusia", "music"),
    ])
    music.write_phone_plays(home, PHONE, [
        (utc("12:30"), utc("12:34"), "com.google.android.apps.youtube.music", "YouTube Music", "Sial", "Mahalini", ""),
    ])
    toml = home / "pipestory.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace("denylist_title_patterns = []", 'denylist_title_patterns = ["*secret*"]'), encoding="utf-8")


def metrics(home):
    return json.loads(q(home, "SELECT metrics_json FROM gold_daily_metrics WHERE story_date = ?", [D])[0][0])


# ----------------------------------------------------------- classifier ---


@pytest.mark.parametrize(
    "title,artist,app,key,kind,want,why",
    [
        ("Anything at all", "Someone", "Spotify", "Spotify.exe", None, True, "music_app"),
        ("Episode 12: deep work", "A Podcast", "Spotify", "Spotify.exe", None, True, "music_app"),  # music apps always count
        ("Sial", "Mahalini", "YouTube Music", "com.google.android.apps.youtube.music", None, True, "music_app"),
        ("Hati-Hati di Jalan", "Tulus - Topic", "Chrome", "chrome.exe", None, True, "topic"),
        ("Shake It Off", "TaylorSwiftVEVO", "Edge", "msedge.exe", None, True, "vevo"),
        ("lofi hip hop radio - beats to relax/study to", "Lofi Girl", "Chrome", "chrome.exe", None, True, "channel"),
        ("Rainy night lo-fi mix", "Some Uploader", "Chrome", "chrome.exe", None, True, "lofi"),
        ("Tulus - Interaksi (Official Music Video)", "Trinity Optima Production", "Chrome", "chrome.exe", None, True, "channel"),
        ("NewJeans - Ditto (Official MV)", "Uploader", "Chrome", "chrome.exe", None, True, "official"),
        ("Yellow (Lyrics)", "Fan Channel", "Chrome", "chrome.exe", None, True, "lyrics"),
        ("Interstellar OST - Main Theme", "Fan Channel", "Chrome", "chrome.exe", None, True, "ost"),
        ("Hindia - Evaluasi", "Some Channel", "Chrome", "chrome.exe", None, True, "artist_song"),
        ("Partition pruning in DuckDB - tutorial", "Data Channel", "Chrome", "chrome.exe", None, False, "not_music"),
        ("How to fix a flaky test - part 2", "Dev Talks", "Chrome", "chrome.exe", None, False, "not_music"),
        ("Tech News - Episode 4", "News Channel", "Chrome", "chrome.exe", None, False, "not_music"),
        ("Building a house in one day", "Vlogger", "Chrome", "chrome.exe", None, False, "unknown"),
        ("holiday.mp3", "Band", "VLC", "vlc.exe", None, True, "audio_file"),
        ("holiday.mp4", "", "VLC", "vlc.exe", "video", False, "video_file"),
    ],
)
def test_classifier(title, artist, app, key, kind, want, why):
    assert music.classify(title, artist, app, key, kind) == (want, why)


def test_overrides_win():
    assert music.classify("Building a house", "Vlogger", "Chrome", "chrome.exe", always=["vlogger"]) == (True, "always")
    assert music.classify("Anything", "Podcast Show", "Spotify", "Spotify.exe", never=["Podcast show"]) == (False, "never")
    assert music.classify("Song", "Band - Topic", "Chrome", "chrome.exe", never=["Band"]) == (False, "never")


def test_tidy_for_display():
    assert music.tidy("Tulus - Interaksi (Official Music Video)", "Trinity Optima Production", "channel") == ("Interaksi", "Tulus")
    assert music.tidy("Hati-Hati di Jalan", "Tulus - Topic", "topic") == ("Hati-Hati di Jalan", "Tulus")
    assert music.tidy("Yellow (Lyrics) | Coldplay", "Fan Channel", "lyrics") == ("Yellow", "Fan Channel")
    assert music.tidy("22", "Taylor Swift", "music_app") == ("22", "Taylor Swift")
    assert music.tidy("lofi hip hop radio - beats to relax", "Lofi Girl", "lofi")[1] == "Lofi Girl"
    assert music.tidy("lofi hip hop radio - beats to relax", "Lofi Girl", "channel")[1] == "Lofi Girl"


# ------------------------------------------------------- silver merging ---


def test_merge_pauses_repeats_and_devices():
    def p(s, e, key="a", dev="pc"):
        return {"start": utc(s), "end": utc(e), "key": key, "device_id": dev}

    out = music.merge([
        p("08:00", "08:03"),
        p("08:05", "08:08"),  # 2 min pause: same listen
        p("08:07", "08:10", dev="phone"),  # the same song on the phone, overlapping: counted once
        p("08:30", "08:33"),  # 20 min later: a new play of the same track
        p("08:01", "08:02", key="b"),
    ])
    a1, b, a2 = sorted(out, key=lambda x: (x["key"], x["start"]))[0], *[x for x in out if x["key"] == "b"], sorted(out, key=lambda x: (x["key"], x["start"]))[1]
    assert (a1["listened_sec"], a1["segments"], a1["devices"]) == (8 * 60, 3, {"pc", "phone"})
    assert a2["listened_sec"] == 3 * 60 and a2["start"] == utc("08:30")
    assert b["listened_sec"] == 60


def test_pipeline_soundtrack(home):
    sim_plays(home)
    set_music(home, phone=True)
    assert run(home, D, episode=False, log=lambda *a: None) == 0
    titles = [r[0] for r in q(home, "SELECT title FROM bronze_media_plays WHERE story_date = ?", [D])]
    assert "Secret Mix" not in titles, "denylisted titles are never stored"
    rows = q(home, "SELECT title, artist, listened_sec, segments, is_music, device FROM silver_music_tracks WHERE story_date = ? ORDER BY start_utc", [D])
    by = {(r[0], r[1]): r for r in rows}
    assert ("Skipped Song", "Band") not in by, "listens under 30 s are dropped"
    first = rows[0]
    assert first[:4] == ("Hati-Hati di Jalan", "Tulus", 6 * 60, 2), "a 2-minute pause is one listen"
    assert by[("Interaksi", "Tulus")][4] is True
    assert by[("Partition pruning in DuckDB - tutorial", "Data Channel")][4] is False
    assert by[("Sial", "Mahalini")][5] == "phone"
    mu = metrics(home)["music"]
    assert mu["counts"] == "music"
    assert {(t["title"], t["artist"]) for t in mu["tracks"]} == {("Hati-Hati di Jalan", "Tulus"), ("22", "Taylor Swift"), ("Interaksi", "Tulus"), ("Sial", "Mahalini")}
    assert mu["top_tracks"][0] == {"title": "Hati-Hati di Jalan", "artist": "Tulus", "plays": 2, "listened_sec": 10 * 60}
    assert mu["top_artists"][0]["artist"] == "Tulus"
    assert all(t["start_local"] and "beat_id" in t for t in mu["tracks"])
    # everything that plays: the tutorial counts too
    set_music(home, phone=True, counts="everything")
    run(home, D, force=True, episode=False, log=lambda *a: None)
    assert any(t["kind"] == "other" for t in metrics(home)["music"]["tracks"])
    # phone off (the default): the phone's songs are not used; PC off: nothing from the PC
    set_music(home, pc=False)
    run(home, D, force=True, episode=False, log=lambda *a: None)
    assert "music" not in metrics(home)


# ----------------------------------------------- what the storyteller hears ---


def _prompt(home, voice="roast"):
    cfg = Config.load(home)
    con = db.connect(Paths(home).db)
    try:
        inp = build_input(con, cfg, D, voice, 1, home)
    finally:
        con.close()
    return inp, system_prompt(voice, music=bool(inp.get("soundtrack")))[0] + "\n" + user_message(inp)


@pytest.mark.parametrize("show", ["story", "list", "off"])
def test_prompt_per_setting(home, show):
    sim_plays(home)
    set_music(home, show=show)
    run(home, D, episode=False, log=lambda *a: None)
    inp, prompt = _prompt(home)
    if show == "story":
        snd = inp["soundtrack"]
        assert {t["title"] for t in snd["tracks"]} >= {"Hati-Hati di Jalan", "22"}
        assert snd["top_artist"] == "Tulus"
        assert "Hati-Hati di Jalan" in prompt and "Soundtrack (INPUT has `soundtrack`)" in prompt
    else:
        assert "soundtrack" not in inp
        for word in ("Hati-Hati di Jalan", "Tulus", "Spotify", "soundtrack", "Soundtrack", "song"):
            assert word not in prompt, f"{show}: {word!r} must not reach the storyteller"
    doc = build_episode(home, D, log=lambda *a: None, toast=False).doc
    if show == "off":
        assert "soundtrack" not in doc
    else:
        assert doc["soundtrack"]["show"] == show
        assert doc["soundtrack"]["tracks"][0]["title"] == "Hati-Hati di Jalan"
        md = (Paths(home).home / "stories").glob("*.md")
        assert any("Today's soundtrack" in p.read_text(encoding="utf-8") for p in md)


def test_switching_list_to_off_rebuilds_the_page(home):
    sim_plays(home)
    set_music(home, show="list")
    run(home, D, log=lambda *a: None)
    set_music(home, show="off")
    res = build_episode(home, D, log=lambda *a: None, toast=False)
    assert res.action == "generated" and "soundtrack" not in res.doc


# ------------------------------------------------------- songs are facts ---


def test_songs_are_facts():
    inp = {"language": "en", "soundtrack": {"tracks": [{"title": "22", "artist": "Taylor Swift", "start": "08:13"}]}}
    ok = {"acts": [{"paragraphs": ['The fix landed to "22" by Taylor Swift at 08:13.']}]}
    assert music_errors(ok, inp) == []
    assert not [e for e in check_episode(ok, inp) if "08:13" in e or "'22'" in e], "a song's numbers and times are facts"
    bad = {"acts": [{"paragraphs": ['Then "Bohemian Rhapsody" by Queen played.']}]}
    assert "not in INPUT.soundtrack" in music_errors(bad, inp)[0]
    assert "no soundtrack" in music_errors({"hook": 'At 10:31 the song "Yellow" was on.'}, {})[0]
    assert music_errors({"hook": 'You said "ship it" at 10:31.'}, {}) == [], "a quote is not a song"


# ------------------------------------------------------ the phone's inbox ---


def test_phone_media_files_do_not_disturb_usage(home):
    """New PC files next to the usage files: the usage reader (and an older pipeline) only
    reads usage-*.jsonl; media lines are deduped by id."""
    music.write_phone_plays(home, PHONE, [(utc("12:30"), utc("12:34"), "com.spotify.music", "Spotify", "Sial", "Mahalini", "")])
    music.write_phone_plays(home, PHONE, [(utc("12:30"), utc("12:34"), "com.spotify.music", "Spotify", "Sial", "Mahalini", "")], batch_id="retry")
    cfg = Config.load(home)
    events, bad, files = android.read_events(home, cfg, D)
    assert events == [] and bad == 0 and files == []
    rows, bad, files = music.read_phone(home, cfg, D)
    assert len(rows) == 1 and bad == 0 and rows[0]["app"] == "Spotify"


def test_settings_validation():
    from pipestory import settings

    v, err = settings.validate({"music": {"counts": "everything", "show": "list", "always_channels": "Lofi Girl\nNCS", "phone": True}})
    assert not err and v["music"] == {"pc": True, "phone": True, "counts": "everything", "show": "list", "always_channels": ["Lofi Girl", "NCS"], "never_channels": []}
    _, err = settings.validate({"music": {"counts": "loud", "show": "radio"}})
    assert set(err) == {"music.counts", "music.show"}
    assert music.settings(Config()) == music.DEFAULTS
