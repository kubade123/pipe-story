"""I3: the heavy-job runner: gating (idle / AC / pause), pause and resume, failures."""

import json
import sys
from datetime import datetime, timedelta, timezone

import pytest

from pipestory import heavy
from pipestory.cli import main

IDLE = lambda: 600.0  # noqa: E731 - 10 minutes without input
BUSY = lambda: 5.0  # noqa: E731
PLUGGED = lambda: True  # noqa: E731
BATTERY = lambda: False  # noqa: E731


def states(home):
    return {j["id"]: j["state"] for j in heavy.load(home)["jobs"]}


def one(home, **p):
    return heavy.enqueue(home, "noop", {"steps": 2, **p})["id"]


@pytest.mark.parametrize("when,idle,ac,runs", [
    ("idle_or_ac", IDLE, BATTERY, True),   # idle, on battery
    ("idle_or_ac", BUSY, PLUGGED, True),   # busy, plugged in
    ("idle_or_ac", BUSY, BATTERY, False),  # busy and on battery
    ("idle", BUSY, PLUGGED, False),
    ("idle", IDLE, BATTERY, True),
    ("ac", IDLE, BATTERY, False),
    ("ac", BUSY, PLUGGED, True),
    ("always", BUSY, BATTERY, True),
])
def test_gate(tmp_path, when, idle, ac, runs):
    heavy.configure(tmp_path, when=when, idle_minutes=5)
    jid = one(tmp_path)
    r = heavy.tick(tmp_path, idle, ac)
    assert (r["ran"] == jid) is runs
    assert states(tmp_path)[jid] == ("done" if runs else "queued")
    if not runs:
        assert r["blocked"]


def test_default_is_idle_or_plugged_in_and_idle_minutes_count(tmp_path):
    assert heavy.load(tmp_path)["settings"] == {"when": "idle_or_ac", "idle_minutes": 5}
    jid = one(tmp_path)
    assert heavy.tick(tmp_path, lambda: 4 * 60.0, BATTERY)["ran"] is None  # 4 min < 5 min
    assert heavy.tick(tmp_path, lambda: 5 * 60.0, BATTERY)["ran"] == jid


def test_unknown_probes_do_not_block(tmp_path):
    jid = one(tmp_path)
    assert heavy.tick(tmp_path, lambda: None, lambda: None)["ran"] == jid


def test_pause_all_and_per_job_pause(tmp_path):
    a, b = one(tmp_path), one(tmp_path)
    heavy.pause_all(tmp_path, True)
    assert heavy.tick(tmp_path, IDLE, PLUGGED)["ran"] is None
    heavy.pause_all(tmp_path, False)
    heavy.set_paused(tmp_path, a, True)
    assert heavy.tick(tmp_path, IDLE, PLUGGED)["ran"] == b  # the paused one is skipped
    assert states(tmp_path) == {a: "paused", b: "done"}
    heavy.set_paused(tmp_path, a, False)
    assert heavy.tick(tmp_path, IDLE, PLUGGED)["ran"] == a
    assert states(tmp_path)[a] == "done" and heavy.load(tmp_path)["jobs"][0]["pct"] == 100


def test_privacy_pause_also_pauses_heavy_jobs(tmp_path):
    jid = one(tmp_path)
    now = datetime(2026, 11, 27, 10, 0)
    ms = int(now.replace(tzinfo=timezone.utc).timestamp() * 1000)
    (tmp_path / "pause_log.jsonl").write_text(
        json.dumps({"target": "pc", "action": "pause", "at_ms": ms - 60_000, "until_ms": ms + 3_600_000}) + "\n", encoding="utf-8"
    )
    r = heavy.tick(tmp_path, IDLE, PLUGGED, now=now)
    assert r["ran"] is None and "paused" in r["blocked"]
    assert heavy.tick(tmp_path, IDLE, PLUGGED, now=now + timedelta(hours=2))["ran"] == jid  # the pause ended


def test_job_gives_way_midway_and_starts_over(tmp_path):
    seen = []

    @heavy.register("two-step")
    def two(job, ctl):
        ctl.check()
        seen.append("step1")
        if not seen[1:]:
            heavy.pause_all(tmp_path, True)  # the owner pauses all while it runs (first time only)
        ctl.check()
        seen.append("step2")

    jid = heavy.enqueue(tmp_path, "two-step")["id"]
    assert heavy.tick(tmp_path, IDLE, PLUGGED)["state"] == "interrupted"
    assert seen == ["step1"] and states(tmp_path)[jid] == "queued"  # waits for the next tick
    heavy.pause_all(tmp_path, False)
    assert heavy.tick(tmp_path, IDLE, PLUGGED)["state"] == "done"
    del heavy.HANDLERS["two-step"]


def test_a_failing_or_unknown_job_does_not_stop_the_queue(tmp_path):
    bad = one(tmp_path, fail="disk full")
    unknown = heavy.enqueue(tmp_path, "nope")["id"]
    good = one(tmp_path)
    for _ in range(3):
        heavy.tick(tmp_path, IDLE, PLUGGED)
    s = states(tmp_path)
    assert s == {bad: "failed", unknown: "failed", good: "done"}
    assert "disk full" in next(j for j in heavy.load(tmp_path)["jobs"] if j["id"] == bad)["error"]


@pytest.mark.skipif(sys.platform == "win32", reason="needs a POSIX shell command")
def test_run_low_stops_its_child_when_asked(tmp_path):
    @heavy.register("sleeper")
    def sleeper(job, ctl):
        ctl.run_low([sys.executable, "-c", "import time; time.sleep(30)"], poll=0.05)

    jid = heavy.enqueue(tmp_path, "sleeper")["id"]
    calls = {"n": 0}

    def idle():  # idle at the gate, busy a moment later
        calls["n"] += 1
        return 600.0 if calls["n"] <= 1 else 1.0

    r = heavy.tick(tmp_path, idle, BATTERY)
    assert r["state"] == "interrupted" and states(tmp_path)[jid] == "queued"
    del heavy.HANDLERS["sleeper"]


def test_low_priority_flags():
    assert heavy.low_priority_flags() == (heavy.BELOW_NORMAL | 0x08000000 if sys.platform == "win32" else 0)


def test_cli_roundtrip(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PIPESTORY_HOME", str(tmp_path))

    def run(*a):
        assert main(["heavy", *a, "--json"]) == 0
        return json.loads(capsys.readouterr().out.strip().splitlines()[-1])

    st = run("add", "--kind", "noop", "--params", '{"steps": 1}')
    jid = st["jobs"][0]["id"]
    assert st["jobs"][0]["state"] == "queued" and not st["paused_all"]
    assert run("pause", "--id", jid)["jobs"][0]["state"] == "paused"
    assert run("resume", "--id", jid)["jobs"][0]["state"] == "queued"
    assert run("pause-all")["paused_all"] is True
    assert run("resume-all")["paused_all"] is False
    assert run("config", "--when", "idle", "--idle-minutes", "10")["settings"] == {"when": "idle", "idle_minutes": 10}
    assert run("remove", "--id", jid)["jobs"] == []
