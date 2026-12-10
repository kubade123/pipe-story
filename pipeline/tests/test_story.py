"""Story beats, cast roles and episode numbering on the fixture days."""

import json
from datetime import date

import duckdb

from m2_days import write_day
from pipestory.run import run

D27, D28, D29, D30 = date(2026, 11, 27), date(2026, 11, 28), date(2026, 11, 29), date(2026, 11, 30)
quiet = {"log": lambda *_: None}


def q(home, sql, *args):
    con = duckdb.connect(str(home / "pipestory.duckdb"), read_only=True)
    try:
        return con.execute(sql, list(args)).fetchall()
    finally:
        con.close()


def beats(home, d, extras=False):
    """The day's own beats by type; with `extras=True` also the further chapters (beat_id D-type-2 ...)."""
    rows = q(home, "SELECT beat_type, start_local, end_local, receipts, evidence, cast_ids, beat_id FROM silver_story_beats WHERE story_date = ? ORDER BY seq", d)
    return {t: {"start": s, "end": e, "r": json.loads(r), "evidence": ev, "cast": json.loads(c)} for t, s, e, r, ev, c, bid in rows if extras or not bid[-2:-1] == "-"}


def test_extra_chapters(home):
    """0.18: further focus arcs / away gaps / rabbit holes become extra chapters (D-type-2)
    after the day's own beats, never more than MAX_BEATS, and the day's own ids do not move."""
    from pipestory import story

    assert run(home, D27, episode=False, **quiet) == 0
    ids = [r[0] for r in q(home, "SELECT beat_id FROM silver_story_beats WHERE story_date = ? ORDER BY seq", D27)]
    own = {f"{D27}-{t}" for t in ("setup", "spiral", "turn", "breakthrough", "interlude", "post_credits")}
    assert own <= set(ids)
    extra = [i for i in ids if i not in own]
    assert extra and all(i.rsplit("-", 1)[1].isdigit() for i in extra)
    assert len(ids) <= story.MAX_BEATS
    # an extra interlude is a real gap of at least EXTRA_GAP_MIN, and never overlaps the primary one
    rows = q(home, "SELECT beat_id, duration_sec FROM silver_story_beats WHERE story_date = ? AND beat_id LIKE '%-interlude-%'", D27)
    assert all(sec >= story.EXTRA_GAP_MIN.total_seconds() for _, sec in rows)


def test_normal_day_beats(home):
    assert run(home, D27, episode=False, **quiet) == 0
    b = beats(home, D27)
    assert list(b) == ["setup", "spiral", "turn", "breakthrough", "interlude", "post_credits"]
    assert b["setup"]["start"] == "08:00" and b["setup"]["end"] == "09:30"
    assert b["setup"]["r"]["active"] == "1h 30m" and b["setup"]["r"]["app_switches"] == 2
    # rabbit hole: the 10:31-10:44 Chrome chain
    sp = b["spiral"]
    assert (sp["start"], sp["end"]) == ("10:31", "10:44")
    assert sp["r"]["pages"] == 7 and sp["r"]["sites"] == 5 and "reddit.com" in sp["r"]["top_sites"]
    # interlude: longest waking gap (17:45 -> 23:30, nothing recorded)
    assert (b["interlude"]["start"], b["interlude"]["end"]) == ("17:45", "23:30")
    assert b["interlude"]["r"]["duration"] == "5h 45m" and b["interlude"]["r"]["asleep_or_off"] == "5h 45m"
    # turn: start of the longest arc; breakthrough: model.py appears at the turn, so end of peak arc
    assert b["turn"]["start"] == "13:00" and b["turn"]["r"]["active"] == "4h 40m"
    assert b["breakthrough"]["start"] == "17:45" and b["breakthrough"]["r"]["peak_arc_active"] == "4h 40m"
    assert b["post_credits"]["start"] == "23:30" and b["post_credits"]["r"]["after_23_time"] == "1h 30m"
    assert "file:main.rs" in b["setup"]["cast"] and "domain:reddit.com" in sp["cast"]
    # scrubbed titles only
    blob = json.dumps(q(home, "SELECT titles, receipts FROM silver_story_beats"))
    for secret in ("hunter2", "10.1.2.3", "budi@example.com"):
        assert secret not in blob
    m = json.loads(q(home, "SELECT metrics_json FROM gold_daily_metrics WHERE story_date = ?", D27)[0][0])
    assert [x["type"] for x in m["story"]["beats"] if x["beat_id"].rsplit("-", 1)[1] in ("setup", "spiral")][:2] == ["setup", "spiral"]
    assert m["story"]["cast"] == {"villain": "file:main.rs", "temptation": "domain:reddit.com", "sidekick": "app:code.exe"}
    assert m["strip"][0] == [240.0, 300.0, "Code.exe", "active"]  # 08:00-09:00 = minutes 240-300 after 04:00


def test_quiet_day_beats(home):
    write_day(home, D28)
    assert run(home, D28, episode=False, **quiet) == 0
    b = beats(home, D28)
    assert list(b) == ["setup", "breakthrough"]  # one short arc: no spiral, interlude, turn or late night
    assert b["setup"]["r"]["duration"] == "25m"


def test_late_night_beats(home):
    write_day(home, D29)
    assert run(home, D29, episode=False, **quiet) == 0
    b = beats(home, D29)
    assert "post_credits" in b
    pc = b["post_credits"]
    assert (pc["start"], pc["end"]) == ("23:00", "02:30")  # the 22:00 segment runs past 23:00
    assert pc["r"]["after_23_time"] == "3h 10m" and pc["r"]["last_activity"] == "02:30"
    assert "spiral" not in b
    # the 20-minute lock at 23:20 starts after waking hours (06:00-23:00): no interlude
    assert "interlude" not in b
    # the first arc (20:00-23:20) is also the longest: no "turn" for it (0.18: a later 25+ min arc is an extra chapter)
    assert set(b) == {"setup", "post_credits", "breakthrough", "turn"} and b["breakthrough"]["start"] == "23:20"
    assert b["turn"]["start"] != b["setup"]["start"]


def test_switching_spiral_and_new_file(home):
    write_day(home, D30)
    run(home, D27, episode=False, **quiet)  # main.rs seen on an earlier day
    assert run(home, D30, episode=False, **quiet) == 0
    b = beats(home, D30)
    sp = b["spiral"]
    assert sp["evidence"] == "switching"
    assert (sp["start"], sp["end"]) == ("09:30", "09:58") and sp["r"]["app_switches"] == 13 and sp["r"]["apps_involved"] == 4
    bt = b["breakthrough"]
    assert bt["evidence"] == "new_file" and bt["r"]["new_file"] == "report.sql" and bt["start"] == "14:30"
    assert bt["r"]["time_on_file"] == "50m"


def test_cast_roles_and_appearances(home):
    run(home, D27, episode=False, **quiet)
    roles = dict(q(home, "SELECT cast_id, role FROM silver_cast_appearances WHERE story_date = ?", D27))
    assert roles["file:main.rs"] == "villain"  # came back to it in 2 separate segments
    assert roles["domain:reddit.com"] == "temptation"  # non-work, most visits
    assert roles["app:code.exe"] == "sidekick"  # most active time
    assert roles["project:pipe-story"] == "place" and roles["domain:github.com"] == "place"
    assert roles["app:applicationframehost.exe"] == "extra"
    write_day(home, D29)
    run(home, D29, episode=False, **quiet)
    dim = {r[0]: r[1:] for r in q(home, "SELECT cast_id, role, appearances, first_seen, last_seen FROM dim_cast_member")}
    assert dim["app:code.exe"] == ("sidekick", 2, D27, D29)
    assert dim["file:main.rs"][1] == 2
    # rerunning a day does not double count
    run(home, D29, force=True, episode=False, **quiet)
    assert q(home, "SELECT appearances FROM dim_cast_member WHERE cast_id = 'app:code.exe'") == [(2,)]


def test_episode_numbering_and_backfill(home):
    write_day(home, D28)
    write_day(home, D29)
    run(home, D27, **quiet)
    run(home, D29, **quiet)
    nums = dict(q(home, "SELECT story_date, episode_no FROM gold_episodes"))
    assert nums == {D27: 1, D29: 2}
    stories = home / "stories"
    assert (stories / "2026-11-29-ep02.md").exists()
    run(home, D28, **quiet)  # backfill: 29 becomes episode 3
    nums = dict(q(home, "SELECT story_date, episode_no FROM gold_episodes"))
    assert nums == {D27: 1, D28: 2, D29: 3}
    assert (stories / "2026-11-29-ep03.md").exists() and not (stories / "2026-11-29-ep02.md").exists()
    assert json.loads((home / "episodes" / "2026-11-29.json").read_text())["episode_no"] == 3
    idx = json.loads((home / "episodes" / "index.json").read_text())["episodes"]
    assert [e["episode_no"] for e in idx] == [3, 2, 1]  # newest first


def test_untracked_browsing_after_midnight_day(home, tmp_path, monkeypatch):
    """Regression from the owner's first real day: the collector only ran 01:28-02:26
    while Chrome history had rabbit holes all day. Beats and cast must only use
    browsing the screen saw; a day that starts after 23:00 has no post-credits."""
    from chrome_fixture import LINK, local, make_history

    d = date(2026, 11, 29)
    rows = [("01:28", "01:46", "chrome.exe", "Steam - Google Chrome", "active"), ("01:46", "02:05", "Orca.exe", "Orca", "active")]
    write_day(home, d, rows)
    visits = [(local(29, f"18:{m:02d}"), f"https://{dom}/x{m}", "p", LINK) for m, dom in zip(range(0, 30, 2), ["github.com", "reddit.com", "news.ycombinator.com", "x.com", "youtube.com"] * 3)]
    visits += [(local(30, f"01:{m}"), f"https://{dom}/y{m}", "p", LINK) for m, dom in zip(range(30, 44, 2), ["steamdb.info", "gta.fandom.com", "accounts.google.com", "steamdb.info", "accounts.google.com", "gta.fandom.com", "google.com"])]
    root = tmp_path / "Chrome2" / "User Data"
    make_history(root / "Default" / "History", visits)
    (root / "Local State").write_text('{"profile": {"info_cache": {"Default": {}}}}')
    monkeypatch.setenv("PIPESTORY_CHROME_USER_DATA", str(root))
    assert run(home, d, episode=False, **quiet) == 0
    b = beats(home, d)
    assert "post_credits" not in b
    sp = b["spiral"]  # the 18:00 rabbit hole was never on screen; the 01:30 one was
    assert sp["start"] >= "01:28" and sp["start"] < "02:00" and sp["r"]["pages"] == 7
    roles = dict(q(home, "SELECT cast_id, role FROM silver_cast_appearances WHERE story_date = ?", d))
    assert "domain:github.com" not in roles and "domain:reddit.com" not in roles  # visits outside tracked time
    assert roles.get("domain:accounts.google.com") != "temptation"
    assert roles["domain:steamdb.info"] == "temptation"


def test_index_feed_fields(home):
    """0.9 feed rows: screen time, a thumbnail (no icon data), the cast without the hero."""
    write_day(home, D29)
    run(home, D29, **quiet)
    e = json.loads((home / "episodes" / "index.json").read_text())["episodes"][0]
    assert {"quiet_day", "screen", "screen_min", "photo", "cast", "acts"} <= e.keys()
    assert e["screen"] and isinstance(e["screen_min"], int)
    assert all(c["role"] != "hero" for c in e["cast"]) and e["cast"]
    if e["photo"]:
        assert "icon" not in json.dumps(e["photo"]) and e["photo"]["caption"]
