"""I2: the morning episode always gets built, or says plainly why not."""

import json
from datetime import date, datetime

import pytest

from pipestory import buildfail, morning
from pipestory.config import Paths
from pipestory.narrator import notify
from pipestory.simulate import simulate

D = date(2026, 11, 27)


def utc(s):
    return datetime.fromisoformat(s)


def test_retries_back_off_then_succeed():
    waits, calls = [], []

    def attempt(n):
        calls.append(n)
        return (n == 2, "HTTP 503 from the model")

    ok, tries, reason = buildfail.with_retries(attempt, (30, 120, 300), waits.append, log=lambda *a: None)
    assert (ok, tries, reason) == (True, 3, "")
    assert waits == [30, 120] and calls == [0, 1, 2]


def test_retries_give_up_with_the_last_reason_and_survive_crashes():
    waits = []

    def attempt(n):
        if n == 1:
            raise RuntimeError("boom")
        return False, f"try {n}"

    ok, tries, reason = buildfail.with_retries(attempt, (1, 2, 3), waits.append, log=lambda *a: None)
    assert not ok and tries == 4 and reason == "try 3" and waits == [1, 2, 3]
    ok, tries, reason = buildfail.with_retries(lambda n: (_ for _ in ()).throw(ValueError("x")), (5,), waits.append, log=lambda *a: None)
    assert not ok and tries == 2 and reason == "ValueError: x"


def test_no_waiting_when_the_first_try_works():
    waits = []
    assert buildfail.with_retries(lambda n: (True, ""), (30,), waits.append) == (True, 1, "")
    assert waits == []


@pytest.mark.parametrize("raw,kind", [
    ("ollama: http://localhost:11434 did not answer within 60 s", "network"),
    ("HTTP 429 from https://api.x/v1: rate limit", "network"),
    ("the narrator failed fact validation twice", "llm"),
    ("IO Error: Could not set lock on file pipestory.duckdb", "locked"),
    ("KeyError: 'x'", "other"),
])
def test_plain_reasons(raw, kind):
    assert buildfail.kind_of(raw) == kind
    text = buildfail.plain(raw)
    assert text and "Traceback" not in text and not text.startswith("cli.")


def test_failure_file_roundtrip(tmp_path):
    assert buildfail.read(tmp_path) is None
    buildfail.record(tmp_path, D, 4, "HTTP 503")
    r = buildfail.read(tmp_path)
    assert r["date"] == "2026-11-27" and r["tries"] == 4 and r["kind"] == "network" and not r["template"]
    buildfail.clear(tmp_path)
    assert buildfail.read(tmp_path) is None


@pytest.fixture
def sim_home(tmp_path, monkeypatch):
    h = tmp_path / "PipeStory"
    monkeypatch.setenv("PIPESTORY_HOME", str(h))
    return h


def test_morning_retries_then_builds(sim_home, monkeypatch):
    simulate(sim_home, "normal-workday", D, 1)
    from pipestory import run as runmod

    real, calls, waits = runmod.run, [], []

    def flaky(*a, **k):
        calls.append(k.get("force"))
        return 1 if len(calls) == 1 else real(*a, **k)

    monkeypatch.setattr("pipestory.run.run", flaky)
    # the first try builds nothing; the second one is a real build
    res = morning.morning(sim_home, utc("2026-11-28T02:00:00"), log=lambda *x: None, toast=False, delays=(7, 9), sleep=waits.append)
    assert res["action"] == "built" and waits == [7] and calls == [False, True]
    assert buildfail.read(sim_home) is None


def test_morning_template_for_a_dead_llm_is_labelled(sim_home, monkeypatch):
    simulate(sim_home, "normal-workday", D, 1)
    cfg = sim_home / "pipestory.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace('fake_mode = "echo"', 'fake_mode = "error"'), encoding="utf-8")
    waits, shown = [], []
    monkeypatch.setattr(notify, "episode_toast", lambda cfg, doc, log: shown.append(doc["validation_status"]))
    res = morning.morning(sim_home, utc("2026-11-28T02:00:00"), log=lambda *x: None, delays=(1, 2), sleep=waits.append)
    ep = json.loads((Paths(sim_home).episodes / f"{D}.json").read_text(encoding="utf-8"))
    assert ep["validation_status"] == "template"
    assert res["action"] == "built" and res["degraded"] and waits == [1, 2] and shown == ["template"]
    assert buildfail.read(sim_home)["template"] is True


def test_cli_build_status_and_health_check(tmp_path, monkeypatch, capsys):
    from pipestory.cli import main
    from pipestory.settings import _build_failure

    monkeypatch.setenv("PIPESTORY_HOME", str(tmp_path))
    assert main(["build-status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["failure"] is None
    assert _build_failure(tmp_path) is None
    buildfail.record(tmp_path, D, 4, "ollama: http://x did not answer within 60 s\nTraceback (most recent call last):\n  boom")
    assert main(["build-status", "--json"]) == 0
    f = json.loads(capsys.readouterr().out)["failure"]
    assert f["date"] == "2026-11-27" and "could not be reached" in f["why"]
    c = _build_failure(tmp_path)
    assert c["status"] == "fail" and c["retry"] == "2026-11-27"
    assert "Traceback" not in c["detail"] and "Traceback" in c["more"]  # raw text only in the collapsed part
