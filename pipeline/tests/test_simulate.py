"""Simulated days (`pipestory simulate`): each scenario builds through the normal
pipeline and produces the beats it is meant to produce; privacy-trap leaks nothing."""

import json
import sqlite3
from datetime import date

import pytest

from pipestory import db
from pipestory.cli import main
from pipestory.config import Paths
from pipestory.run import run
from pipestory.simulate import PRIVACY_SECRETS, SCENARIOS, check_day, chrome_dir, find_secrets, simulate

D = date(2026, 11, 27)
SEEDS = (1, 2, 3)


@pytest.fixture
def sim_home(tmp_path, monkeypatch):
    h = tmp_path / "PipeStory"
    monkeypatch.setenv("PIPESTORY_HOME", str(h))
    return h


def build(home, scenario, seed=1, d=D):
    m = simulate(home, scenario, d, seed)
    assert run(home, d, force=True, log=lambda *a: None, chrome_dir=chrome_dir(home), ep_opts={"toast": False}) == 0
    con = db.connect(Paths(home).db)
    try:
        return m, check_day(con, m), con.execute("SELECT episode_json FROM gold_episodes WHERE story_date = ?", [d]).fetchone()
    finally:
        con.close()


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("scenario", list(SCENARIOS))
def test_scenario_produces_its_beats(sim_home, scenario, seed):
    m, problems, ep = build(sim_home, scenario, seed)
    assert problems == [], f"{scenario} seed {seed}: {problems}"
    doc = json.loads(ep[0])
    assert doc["validation_status"] == "passed"  # the fake narrator's episode passes the fact checker
    assert doc["quiet_day"] is scenario.endswith("quiet-day")


def test_deterministic_with_seed(tmp_path):
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    for h, seed in ((a, 7), (b, 7), (c, 8)):
        simulate(h, "rabbit-hole-morning", D, seed)
    spool = lambda h: (h / "spool" / f"{D}.jsonl").read_bytes()  # noqa: E731

    def visits(h):
        con = sqlite3.connect(chrome_dir(h) / "Default" / "History")
        try:
            return con.execute("SELECT u.url, v.visit_time FROM visits v JOIN urls u ON u.id = v.url ORDER BY v.id").fetchall()
        finally:
            con.close()

    assert spool(a) == spool(b) and visits(a) == visits(b)
    assert spool(a) != spool(c)


def test_spool_format_matches_the_collector(sim_home):
    simulate(sim_home, "late-night", D, 1)
    rows = [json.loads(x) for x in (sim_home / "spool" / f"{D}.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {tuple(sorted(r)) for r in rows} == {
        ("app_key", "device_id", "end_reason", "end_utc", "source", "start_utc", "state", "story_date", "v", "window_title")
    }
    assert all(r["story_date"] == "2026-11-27" and r["end_utc"] > r["start_utc"] for r in rows)
    assert rows[-1]["end_utc"] < "2026-11-27T21:00:00Z"  # ends before 04:00 local (+07:00) the next morning


def test_privacy_trap_leaks_nothing(sim_home):
    m, problems, _ = build(sim_home, "privacy-trap")
    assert problems == []
    assert m["secrets"] == PRIVACY_SECRETS
    texts = {}
    for p in sim_home.rglob("*"):
        rel = p.relative_to(sim_home)
        if p.is_file() and rel.parts[0] in ("logs", "episodes", "stories", "reports"):
            texts[str(rel)] = p.read_text(encoding="utf-8", errors="replace")
    assert any("payload" in k for k in texts), "the prompt payload log is part of the check"
    con = db.connect(Paths(sim_home).db)
    try:
        for t in ("silver_story_beats", "silver_cast_appearances", "gold_daily_metrics", "gold_episodes", "gold_story_photos", "silver_voice_insights"):
            texts[t] = json.dumps(con.execute(f"SELECT * FROM {t}").fetchall(), default=str)
    finally:
        con.close()
    assert find_secrets(texts, PRIVACY_SECRETS) == []
    # the check itself finds a planted secret, in any of its forms
    assert find_secrets({"x": "call 0812 5550 1234"}, {"phone": PRIVACY_SECRETS["phone"]})
    assert find_secrets({"x": "host 10.20.30.40 up"}, PRIVACY_SECRETS)[0]["secret"] == "ipv4"


def test_cli_simulate_and_build(sim_home, capsys):
    assert main(["simulate", "--scenario", "list"]) == 0
    assert capsys.readouterr().out.split() == list(SCENARIOS)
    assert main(["simulate", "--scenario", "fragmented", "--date", "2026-11-27", "--seed", "4", "--build"]) == 0
    out = capsys.readouterr().out
    assert "beats as expected" in out and "chrome:" in out
    assert main(["simulate", "--scenario", "nope"]) == 2


def test_privacy_trap_full_prompt(sim_home):
    """The exact text the storyteller gets (system prompt + INPUT) for privacy-trap,
    in every voice: none of the 24 seeded secrets, no IPv4/IPv6 literal."""
    from pipestory.config import Config
    from pipestory.narrator.engine import build_input, system_prompt, user_message
    from pipestory.scrub import R_IPV4, R_IPV6, _is_ipv6, _valid_ipv4

    m, problems, _ = build(sim_home, "privacy-trap")
    assert problems == [] and len(m["secrets"]) == 24
    con = db.connect(Paths(sim_home).db)
    try:
        for voice in ("roast", "coach", "noir"):
            inp = build_input(con, Config.load(sim_home), D, voice, 1)
            prompt = system_prompt(voice)[0] + "\n" + user_message(inp)
            assert find_secrets({"prompt": prompt}, m["secrets"]) == []
            ips = [x.group(0) for x in R_IPV4.finditer(prompt) if _valid_ipv4(x.group(0))]
            ips += [x.group(0) for x in R_IPV6.finditer(prompt) if _is_ipv6(x.group(0))]
            assert ips == []
            assert "corp.acme.local" not in prompt.lower()
    finally:
        con.close()
