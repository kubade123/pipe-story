"""Narrator engine: schema, fact validator (pass / retry / template), quiet
days, Markdown, idempotency, prompt logs and the CLI. Fake provider only."""

import json
from datetime import date
from pathlib import Path

import duckdb
import pytest

from m2_days import write_day
from pipestory.cli import main
from pipestory.narrator import engine, facts, render
from pipestory.narrator.template import template_episode
from pipestory.run import run

D = date(2026, 11, 27)
FIX = Path(__file__).parent / "fixtures"
quiet = {"log": lambda *_: None}


def q(home, sql, *args):
    con = duckdb.connect(str(home / "pipestory.duckdb"), read_only=True)
    try:
        return con.execute(sql, list(args)).fetchall()
    finally:
        con.close()


def set_llm(home, **kv):
    p = home / "pipestory.toml"
    text = p.read_text().split("[llm]")[0]
    lines = "\n".join(f"{k} = {json.dumps(v)}" for k, v in kv.items())
    p.write_text(text + "[llm]\n" + lines + "\n\n[notify]\ntoast = false\n")


def narrator_input(home, voice="roast"):
    from pipestory import db
    from pipestory.config import Config, Paths

    con = db.connect(Paths(home).db)
    try:
        return engine.build_input(con, Config.load(home), D, voice, engine.episode_number(con, D))
    finally:
        con.close()


def episode_row(home, d=D):
    r = q(home, "SELECT episode_no, title, voice, validation_status, episode_json, mode, model, prompt_version FROM gold_episodes WHERE story_date = ?", d)
    return r[0] if r else None


# ------------------------------------------------------------ validator ----


@pytest.fixture
def built(home):
    assert run(home, D, episode=False, **quiet) == 0
    return home


def test_recorded_fixture_passes_schema_and_facts(built):
    inp = narrator_input(built)
    ep, errs = engine.evaluate((FIX / "llm" / "2026-11-27.roast.json").read_text(), inp)
    assert errs == []
    assert ep["title"] == "The Byzantine Morning"


def test_template_passes_its_own_validator(built):
    for voice in ("roast", "coach", "noir"):
        inp = narrator_input(built, voice)
        ep = template_episode(inp)
        assert engine.schema_errors(ep) == []
        assert facts.check_episode(ep, inp) == [], voice


def test_schema_rejects_bad_shape(built):
    inp = narrator_input(built)
    ep = template_episode(inp)
    del ep["title"]
    ep["acts"][0]["paragraphs"] = []
    errs = engine.schema_errors(ep)
    assert any("title" in e for e in errs) and any("paragraphs" in e for e in errs)
    _, errs = engine.evaluate("Sure! Here is your episode.", inp)
    assert errs and errs[0].startswith("not valid JSON")


@pytest.mark.parametrize(
    "text,ok",
    [
        ("At 10:31 you opened Reddit.", True),
        ("At 10:32 you opened Reddit.", False),  # time not in the data
        ("4h 40m of focus", True),
        ("280 minutes of focus", True),  # same duration, other format
        ("4 hours and 40 minutes of focus", True),
        ("nearly 5 hours of focus", True),  # whole hours: within 30 minutes
        ("8 hours of focus", False),
        ("2h 25m of focus", False),
        ("7 pages on 5 sites", True),
        ("seven pages", True),
        ("fourteen tabs", False),
        ("99 tabs", False),
        ("coverage was 96%", True),
        ("coverage was 80%", False),
        ("Thirteen minutes later", True),
        ("from 23:30 until 01:00.", True),
        ("until 09:30: done", True),
        ("partition_v4.sql and main.rs", True),  # numbers inside names are not facts
        ("In 2026 you", True),  # year of the story date
        ("In 1999 you", False),
    ],
)
def test_fact_formats(built, text, ok):
    inp = narrator_input(built)
    a = facts.allowed_facts(inp)
    assert (facts.check_text("t", text, a) == []) is ok, facts.check_text("t", text, a)


def test_hook_must_reference_a_beat_time(built):
    inp = narrator_input(built)
    ep = template_episode(inp)
    ep["hook"] = "Once upon a time, a person opened a laptop and the day began with great intentions."
    assert any(e.startswith("hook:") for e in facts.check_episode(ep, inp))
    ep["hook"] = "At 11:10 the coffee ran out."  # a real time, but not a beat start/end
    assert any(e.startswith("hook:") for e in facts.check_episode(ep, inp))


def test_unknown_beat_and_avoid_topics(built):
    inp = narrator_input(built)
    ep = template_episode(inp)
    ep["acts"][0]["beat_id"] = "2026-11-27-made-up"
    ep["learned"] = ["You think about your salary a lot."]
    errs = facts.check_episode(ep, inp)
    assert any("made-up" in e for e in errs) and any("salary" in e for e in errs)


# ---------------------------------------------------- pass / retry / template


def test_fixture_provider_passes(home):
    set_llm(home, provider="fake", fake_mode="fixture", fake_fixture_dir=str(FIX / "llm"))
    assert run(home, D, **quiet) == 0
    no, title, voice, st, ej, mode, model, pv = episode_row(home)
    assert (no, title, voice, st, mode, model) == (1, "The Byzantine Morning", "roast", "passed", "story", "fake-1")
    assert pv == "base-12+roast-4+en-1"
    doc = json.loads(ej)
    assert doc["hook"].startswith("At 10:31") and doc["validation_notes"] == []
    assert [a["beat_id"].split("-")[-1] for a in doc["acts"]] == ["setup", "spiral", "turn", "breakthrough", "interlude", "post_credits"]
    assert doc["cast"][1] == {"cast_id": "file:main.rs", "name": "main.rs", "role": "villain", "line": "opened, closed, opened again"}
    assert doc["cast_details"]["file:main.rs"]["appearances"] == 1
    assert doc["stats"][0] == {"id": "screen", "label": "on screen", "value": "9h 10m", "min": 550}
    assert doc["strip"] and doc["key_facts"][0] == "screen time 9h 10m"


def test_retry_then_pass(home):
    set_llm(home, provider="fake", fake_mode="invalid_once")
    run(home, D, **quiet)
    _, _, _, st, ej, *_ = episode_row(home)
    doc = json.loads(ej)
    assert st == "retried"
    assert any("03:33" in n for n in doc["validation_notes"]) and any("99" in n for n in doc["validation_notes"])
    logs = sorted(p for p in (home / "logs" / "prompts" / "2026-11-27").glob("*.json") if "-mode-" not in p.name)  # the episode's (not the moments')
    names = [p.name.split("-", 1)[1] for p in logs]
    assert names == ["roast-attempt1.json", "roast-attempt2.json", "roast-payload.json"]
    # the retry request lists the violations
    a2 = json.loads(logs[1].read_text())
    assert a2["violations"] == []


def test_invalid_twice_falls_back_to_template(home):
    set_llm(home, provider="fake", fake_mode="invalid")
    assert run(home, D, **quiet) == 0  # the day still completes
    _, title, _, st, ej, _, model, _ = episode_row(home)
    doc = json.loads(ej)
    assert st == "template" and model == "template"
    assert doc["fallback_reason"] == "the narrator failed fact validation twice"
    assert doc["acts"] and title
    assert doc["lenses"] and doc["question"]  # 0.18: the template tells the lenses too, from the same facts
    assert facts.check_episode({k: doc[k] for k in ("hook", "acts", "cast", "dek", "lenses", "question", *(("in_your_words",) if "in_your_words" in doc else ()))}, narrator_input(home)) == []
    steps = dict(q(home, "SELECT step, status FROM ops_pipeline_runs WHERE step = 'episode'"))
    assert steps == {"episode": "warn"}


def test_provider_error_falls_back(home):
    set_llm(home, provider="fake", fake_mode="error")
    run(home, D, **quiet)
    doc = json.loads(episode_row(home)[4])
    assert doc["validation_status"] == "template" and "fake provider configured to fail" in doc["fallback_reason"]


# ----------------------------------------------------------- quiet days ----


def test_quiet_day_episode(home):
    write_day(home, date(2026, 11, 28))
    run(home, date(2026, 11, 28), **quiet)
    doc = json.loads(episode_row(home, date(2026, 11, 28))[4])
    assert doc["quiet_day"] is True
    assert "edges of today" in doc["hook"]
    assert len(doc["acts"]) <= 1 and "voice or text note" in doc["next_time"]["body"]


def test_empty_day_still_gets_an_episode(home):
    (home / "spool" / "2026-11-27.jsonl").unlink()
    d = date(2026, 11, 26)
    assert run(home, d, **quiet) == 0
    doc = json.loads(episode_row(home, d)[4])
    assert doc["quiet_day"] and doc["validation_status"] == "template"
    assert doc["fallback_reason"] == "no screen activity recorded for this day"
    assert doc["acts"] == [] and doc["title"] == "The Edges of Today"


# --------------------------------------------------- markdown and files ----


def test_markdown_output(home):
    set_llm(home, provider="fake", fake_mode="fixture", fake_fixture_dir=str(FIX / "llm"))
    run(home, D, **quiet)
    md = (home / "stories" / "2026-11-27-ep01.md").read_text(encoding="utf-8")
    head = md.split("---\n")[1]
    for line in (
        "date: 2026-11-27",
        "episode: 1",
        'title: "The Byzantine Morning"',
        "voice: roast",
        'screen_time: "9h 10m"',
        'top_apps: ["VS Code", "Chrome", "a Store app", "Windows Terminal", "Slack"]',
        "tags: [pipestory, pipestory/episode, pipestory/voice/roast]",
        "validation: passed",
    ):
        assert line in head, line
    assert "# The Byzantine Morning" in md
    assert "## 10:31 · Act II · The spiral" in md
    assert "==7 pages on 5 sites==" in md
    assert "`7 pages in 13m`" in md
    assert "## Next time, on PipeStory" in md and "## What I've learned about you" in md
    assert md == q(home, "SELECT episode_markdown FROM gold_episodes")[0][0]
    assert render.markdown_name(D, 7) == "2026-11-27-ep07.md"


def test_stories_dir_from_config(home, tmp_path):
    out = tmp_path / "Obsidian Vault" / "PipeStory"
    p = home / "pipestory.toml"
    p.write_text(f'stories_dir = "{out.as_posix()}"\n' + p.read_text())
    run(home, D, **quiet)
    assert (out / "2026-11-27-ep01.md").exists()


def test_idempotent_and_voice_switch(home):
    run(home, D, **quiet)
    first = episode_row(home)
    gen1 = json.loads(first[4])["generated_at"]
    assert run(home, D, **quiet) == 0  # already built: episode is up to date, not rewritten
    assert json.loads(episode_row(home)[4])["generated_at"] == gen1
    lines = []
    from pipestory.narrator.engine import build_episode

    r = build_episode(home, D, voice="noir", log=lines.append)
    assert r.action == "generated" and episode_row(home)[2] == "noir"
    assert r.doc["acts"][0]["kicker"].startswith("Exhibit A")
    r = build_episode(home, D, voice="roast", log=lines.append)
    assert r.action == "restored" and json.loads(episode_row(home)[4])["generated_at"] == gen1
    r = build_episode(home, D, voice="roast", log=lines.append)
    assert r.action == "unchanged"
    r = build_episode(home, D, voice="roast", force=True, log=lines.append)
    assert r.action == "generated"
    assert q(home, "SELECT count(*) FROM gold_episodes") == [(1,)]
    assert len(list((home / "stories").glob("*.md"))) == 1
    # a forced rebuild of the day keeps one episode row and one file
    run(home, D, force=True, **quiet)
    assert q(home, "SELECT count(*) FROM gold_episodes") == [(1,)]
    assert sorted(p.name for p in (home / "episodes" / "voices").iterdir()) == ["2026-11-27.noir.json", "2026-11-27.roast.json"]


def test_prompt_payload_is_scrubbed_gold_only(home):
    run(home, D, **quiet)
    payload = next(p for p in (home / "logs" / "prompts" / "2026-11-27").glob("*-payload.json") if "-mode-" not in p.name).read_text(encoding="utf-8")
    for secret in ("hunter2", "10.1.2.3", "budi@example.com", "SECRET123", "admin:", "mybank"):
        assert secret not in payload, secret
    body = json.loads(payload)
    assert body["leaves_this_pc"] is False and body["provider"] == "fake"
    inp = json.loads(body["request"]["messages"][1]["content"].split("INPUT:", 1)[1])
    assert set(inp) == {"story_date", "episode_no", "voice", "language", "quiet_day", "profile", "day", "beats", "strongest_beat_id", "cast", "previous_episodes", "depth", "lenses", "poster_genre"}
    assert inp["profile"]["weekly_goal"] == "ship the partition fix"
    assert inp["strongest_beat_id"] == "2026-11-27-spiral"


def test_memory_of_previous_episodes(home):
    write_day(home, date(2026, 11, 29))
    run(home, D, **quiet)
    run(home, date(2026, 11, 29), **quiet)
    from pipestory import db
    from pipestory.config import Config, Paths

    con = db.connect(Paths(home).db)
    try:
        inp = engine.build_input(con, Config.load(home), date(2026, 11, 29), "roast", 2)
    finally:
        con.close()
    prev = inp["previous_episodes"]
    assert len(prev) == 1 and prev[0]["episode_no"] == 1 and prev[0]["key_facts"][0] == "screen time 9h 10m"
    doc = json.loads(episode_row(home, date(2026, 11, 29))[4])
    assert doc["previously_on"].startswith("Last time")
    main_rs = next(c for c in inp["cast"] if c["cast_id"] == "app:code.exe")
    assert main_rs["appearances"] == 2


def test_cli_episode_json(home, capsys):
    assert main(["run", "--date", "2026-11-27", "--no-episode"]) == 0
    capsys.readouterr()
    assert main(["episode", "--date", "2026-11-27", "--voice", "coach", "--json"]) == 0
    out = capsys.readouterr().out
    doc = json.loads(out)
    assert doc["voice"] == "coach" and doc["episode_no"] == 1 and doc["mode"] == "story"
    assert main(["episodes", "--json"]) == 0
    idx = json.loads(capsys.readouterr().out)
    assert idx["episodes"][0]["title"] == doc["title"]
    assert main(["episode", "--date", "2026-11-20"]) == 2  # no data built for that day


def test_compound_number_words():
    """Live eval (fragmented day): "Forty-eight app switches" was read as "eight app switches"
    and the episode fell back to the template although 48 was in the data."""
    a = facts.Allowed(counts={48}, minutes={45.0})
    assert facts.check_text("t", "Forty-eight app switches later, the plan stood.", a) == []
    assert facts.check_text("t", "forty eight switches", a) == []
    assert facts.check_text("t", "forty-five minutes of hopping", a) == []
    assert facts.check_text("t", "Forty-nine app switches", a) != []
    assert facts.check_text("t", "eight app switches", a) != []
