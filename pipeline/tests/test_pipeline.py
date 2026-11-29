"""Full pipeline on the fixture day 2026-11-27 (Jakarta, +07:00) with golden
metrics. Expected numbers are worked out by hand in tests/fixtures/README.md."""

import json
from datetime import date

import duckdb
import pytest

from pipestory import db
from pipestory.cli import main
from pipestory.run import run

D = date(2026, 11, 27)


def q(home, sql, *args):
    con = duckdb.connect(str(home / "pipestory.duckdb"), read_only=True)
    try:
        return con.execute(sql, list(args)).fetchall()
    finally:
        con.close()


def metrics(home):
    return json.loads(q(home, "SELECT metrics_json FROM gold_daily_metrics WHERE story_date = ?", D)[0][0])


def counts(home):
    return {t: q(home, f"SELECT count(*) FROM {t} WHERE story_date = ?", D)[0][0] for t in db.PARTITIONED}


def test_golden_metrics(home):
    assert run(home, D, log=lambda *_: None) == 0
    m = metrics(home)
    assert m["totals"] == {
        "active_sec": 31200,
        "passive_sec": 1800,
        "idle_sec": 900,
        "locked_sec": 900,
        "paused_sec": 0,
        "screen_sec": 33000,
        "tracked_sec": 34800,
    }
    assert m["first_activity_local"] == "08:00"
    assert m["last_activity_local"] == "01:00"
    assert m["app_switches"] == 8
    assert m["late_night_sec"] == 5400
    apps = {a["app_key"]: (a["active_sec"], a["passive_sec"], a["idle_sec"], a["late_night_sec"]) for a in m["top_apps"]}
    assert apps == {
        "Code.exe": (20400, 0, 900, 0),
        "chrome.exe": (8400, 1800, 0, 5400),
        "ApplicationFrameHost.exe": (1200, 0, 0, 0),
        "slack.exe": (600, 0, 0, 0),
        "WindowsTerminal.exe": (600, 0, 0, 0),
    }
    assert "KeePassXC.exe" not in apps  # app denylist drops rows
    assert m["top_apps"][0]["app_key"] == "Code.exe"
    assert m["focus"]["arc_count"] == 4
    assert m["focus"]["longest_arc"] == {"start_local": "13:00", "end_local": "17:45", "primary_app": "Code.exe", "active_sec": 16800, "switch_count": 1}
    assert m["browsing"] == {
        "visits": 15,
        "distinct_domains": 9,
        "chains": 4,
        "rabbit_holes": 1,
        "top_domains": m["browsing"]["top_domains"],
    }
    assert m["coverage"]["coverage_pct"] == pytest.approx(96.46, abs=0.01)
    assert m["coverage"]["unlocked_sec"] == 33900 and m["coverage"]["attributed_sec"] == 32700
    dq = {c["check"]: c["status"] for c in m["data_quality"]}
    assert dq == {
        "coverage_vs_unlocked_time": "pass",
        "no_overlapping_segments": "pass",
        "no_active_segment_over_4h": "fail",  # 13:00-17:30 is 4.5 h: recorded, run still completes
        "timeline_has_rows": "pass",
    }
    assert m["scrubber"]["by_rule"]["email"] >= 1 and m["scrubber"]["by_rule"]["ip"] >= 1


def test_silver_tables(home):
    run(home, D, log=lambda *_: None)
    arcs = q(home, "SELECT primary_app, active_sec, switch_count FROM silver_focus_arcs WHERE story_date = ? ORDER BY start_utc", D)
    assert arcs == [("Code.exe", 5400, 2), ("chrome.exe", 3600, 2), ("Code.exe", 16800, 1), ("chrome.exe", 5400, 0)]
    chains = q(
        home,
        "SELECT page_count, distinct_domains, is_rabbit_hole, work_pct FROM silver_browse_chains WHERE story_date = ? ORDER BY start_utc",
        D,
    )
    assert chains == [(2, 2, False, 100.0), (1, 1, False, 0.0), (7, 5, True, 0.0), (5, 4, False, 80.0)]
    att = dict(q(home, "SELECT match_type, count(*) FROM silver_tab_attribution WHERE story_date = ? GROUP BY 1", D))
    assert att == {"title": 3, "nearest": 1}
    # overlap between chrome (until 11:00) and slack (from 10:58) trimmed
    slack = q(home, "SELECT duration_sec FROM silver_activity_timeline WHERE app_key = 'slack.exe'")
    assert slack == [(600,)]
    # titles are scrubbed in silver, raw secrets never reach it
    titles = " ".join(t or "" for (t,) in q(home, "SELECT title_scrubbed FROM silver_activity_timeline"))
    for secret in ("hunter2", "10.1.2.3", "budi@example.com"):
        assert secret not in titles
    # gold never holds raw titles
    gold = q(home, "SELECT metrics_json FROM gold_daily_metrics")[0][0]
    assert "hunter2" not in gold and "SECRET123" not in gold
    # dims from config + data
    assert ("github.com", "work", True) in q(home, "SELECT domain, category, is_work FROM dim_domain")
    assert q(home, "SELECT is_passive FROM dim_app WHERE app_key = 'Zoom.exe'") == [(True,)]
    assert q(home, "SELECT device_id, kind FROM dim_device") == [("win-test000000001", "windows")]
    hourly = q(home, "SELECT sum(active_sec) FROM fct_activity_hourly WHERE story_date = ?", D)
    assert hourly == [(31200,)]


def test_idempotent(home):
    assert run(home, D, log=lambda *_: None) == 0
    first = counts(home)
    assert first["bronze_window_segments"] == 12  # 13 rows, 1 denylisted; malformed and other-day rows ignored
    # second run without --force is skipped
    assert run(home, D, log=lambda *_: None) == 0
    assert q(home, "SELECT status FROM ops_pipeline_runs WHERE step = 'run'") == [("skipped",)]
    # forced rebuild replaces partitions: same row counts
    assert run(home, D, force=True, log=lambda *_: None) == 0
    assert counts(home) == first
    runs = q(home, "SELECT count(DISTINCT run_id) FROM ops_pipeline_runs WHERE step = 'gold_daily_metrics'")
    assert runs == [(2,)]


def test_ops_steps_recorded(home):
    run(home, D, log=lambda *_: None)
    steps = q(home, "SELECT step, status FROM ops_pipeline_runs ORDER BY started_at")
    names = [s for s, _ in steps]
    assert names[:2] == ["ingest_spool", "ingest_chrome"] and "gold_daily_metrics" in names
    assert all(st in ("ok", "warn") for _, st in steps), steps


def test_missing_spool_still_completes(home):
    (home / "spool" / "2026-11-27.jsonl").unlink()
    assert run(home, D, log=lambda *_: None) == 0
    m = metrics(home)
    assert m["totals"]["tracked_sec"] == 0
    assert {c["check"]: c["status"] for c in m["data_quality"]}["coverage_vs_unlocked_time"] == "skip"


def test_cli_run_and_ops(home, capsys):
    assert main(["run", "--date", "2026-11-27"]) == 0
    assert main(["ops", "--date", "2026-11-27"]) == 0
    out = capsys.readouterr().out
    assert "ops_pipeline_runs" in out and "no_active_segment_over_4h" in out
    with pytest.raises(SystemExit):
        main(["run", "--date", "27/11/2026"])
