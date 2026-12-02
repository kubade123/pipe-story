"""0.18: more material (extra chapters), lenses (selection, facts, the template, the
validator on the new sections), the person's own words, "Go deeper"."""

import copy
import json
from datetime import date

import pytest

from m2_days import write_day
from pipestory import db, i18n, lenses
from pipestory.config import Config, Paths
from pipestory.narrator import engine, facts, render
from pipestory.narrator.engine import schema_errors
from pipestory.narrator.template import template_episode
from pipestory.run import run

D27, D28, D29, D30 = date(2026, 11, 27), date(2026, 11, 28), date(2026, 11, 29), date(2026, 11, 30)
quiet = {"log": lambda *_: None}


def make_input(home, d=D27, voice="roast", depth="standard", lang="en"):
    con = db.connect(Paths(home).db)
    try:
        return engine.build_input(con, Config.load(home), d, voice, engine.episode_number(con, d), None, lang, None, depth)
    finally:
        con.close()


@pytest.fixture
def built(home):
    assert run(home, D27, episode=False, **quiet) == 0
    return home


# ------------------------------------------------------------ selection ----


def cands(**scores):
    return {k: {"facts": {"x": k}, "score": v} for k, v in scores.items()}


def test_select_counts_by_depth_and_orders_by_score():
    c = cands(energy=60, avoidance=55, patterns=50, small_wins=45, influences=40, zoom_out=35)
    assert lenses.select(c, [], "standard", D27) == ["energy", "avoidance", "patterns"]  # canonical order
    assert lenses.select(c, [], "deep", D27) == ["energy", "avoidance", "patterns", "small_wins", "influences"]
    assert lenses.select(cands(energy=60), [], "deep", D27) == ["energy"]  # never padded with what the data lacks


def test_select_rotates_what_was_used_recently():
    c = cands(energy=60, avoidance=55, patterns=50, small_wins=45, influences=40, zoom_out=35)
    # energy and avoidance opened the last episode: they sit this one out
    got = lenses.select(c, [["energy", "avoidance", "patterns"]], "standard", D28)
    assert "energy" not in got and "avoidance" not in got and "patterns" not in got
    # a lens that is the only strong one still comes back after a long enough pause
    assert "energy" in lenses.select(cands(energy=95, avoidance=30, patterns=30, small_wins=30), [[], [], [], ["energy"]], "standard", D28)
    # with six lenses available, consecutive episodes never tell the same trio (and the two before are not repeated first)
    seen, recent = [], []
    for i in range(4):
        pick = lenses.select(c, recent, "standard", date(2026, 12, 1 + i))
        seen.append(pick)
        recent = [pick] + recent
    assert all(a != b for a, b in zip(seen, seen[1:])) and not set(seen[0]) & set(seen[1])


def test_select_is_stable_and_quiet_days_get_none():
    c = cands(energy=50, avoidance=50, patterns=50, small_wins=50)
    assert lenses.select(c, [], "standard", D27) == lenses.select(copy.deepcopy(c), [], "standard", D27)  # same day, same pick
    assert lenses.select(c, [], "standard", D27, quiet=True) == []
    assert lenses.select({}, [], "deep", D27) == []


# ---------------------------------------------------------------- facts ----


def test_lens_facts_of_the_fixture_day(built):
    inp = make_input(built)
    byid = {x["lens_id"]: x["facts"] for x in inp["lenses"]}
    assert 1 <= len(byid) <= 3 and set(byid) <= set(lenses.LENS_IDS)
    con = db.connect(Paths(built).db, read_only=True)
    try:
        m = json.loads(con.execute("SELECT metrics_json FROM gold_daily_metrics WHERE story_date = ?", [D27]).fetchone()[0])
        beats = engine.load_beats(con, D27)
        cast = [c for c in engine.load_cast(con, D27) if c["role"] != "extra"]
        allc = lenses.compute(con, Config.load(built), D27, m, beats, cast, {"weekly_goal": "ship it"}, None, [])
    finally:
        con.close()
    e = allc["energy"]["facts"]
    assert e["sharpest_part"] == "afternoon"  # the 13:00-17:45 arc
    assert {p["part"] for p in e["parts"]} >= {"morning", "afternoon"}
    assert all(p["longest_focus"] and "active_min" in p for p in e["parts"])
    a = allc["avoidance"]["facts"]
    assert a["temptation"]["name"] == "reddit.com" and a["came_back_to"]["name"] == "main.rs"
    z = allc["zoom_out"]["facts"]
    assert z["weekday_no"] == 5 and z["weekly_goal"] == "ship it" and z["days_with_data_this_week"] == 1
    assert "patterns" not in allc and "influences" in allc or "influences" not in allc  # no history yet: no patterns
    assert "patterns" not in allc


def test_patterns_and_small_wins_need_history(home):
    for d in (D27, D29, D30):
        if d != D27:
            write_day(home, d)
        assert run(home, d, episode=False, **quiet) == 0
    con = db.connect(Paths(home).db, read_only=True)
    try:
        assert len(lenses.history(con, date(2026, 12, 1))) >= 3
        m = json.loads(con.execute("SELECT metrics_json FROM gold_daily_metrics WHERE story_date = ?", [D30]).fetchone()[0])
        beats = engine.load_beats(con, D30)
        cast = [c for c in engine.load_cast(con, D30) if c["role"] != "extra"]
        allc = lenses.compute(con, Config.load(home), D30, m, beats, cast, {}, None, [])
        two = lenses.compute(con, Config.load(home), D29, json.loads(con.execute("SELECT metrics_json FROM gold_daily_metrics WHERE story_date = ?", [D29]).fetchone()[0]), engine.load_beats(con, D29), [], {}, None, [])
    finally:
        con.close()
    assert "patterns" not in two  # D29 has only D27 before it
    if "patterns" in allc:
        rows = allc["patterns"]["facts"]["compared"]
        assert all(r["vs_usual"] in ("more", "less", "same") for r in rows) and allc["patterns"]["facts"]["days_compared"] >= 3


def test_patterns_row_compares_with_the_usual():
    assert lenses._vs(100, 100) == "same" and lenses._vs(110, 100) == "same" and lenses._vs(130, 100) == "more" and lenses._vs(50, 100) == "less"
    assert lenses._clock_mean(["23:00", "01:00"], 4) == "00:00"  # small hours count after midnight


def test_quiet_day_has_no_lenses_and_stays_short(home):
    write_day(home, D28)
    assert run(home, D28, episode=False, **quiet) == 0
    inp = make_input(home, D28, depth="deep")
    assert inp["quiet_day"] and inp["depth"] == "standard" and "lenses" not in inp
    ep = template_episode(inp)
    assert "lenses" not in ep and "question" not in ep


# --------------------------------------------------- template + validator ---


def test_template_tells_every_lens_and_passes_the_checker(built):
    inp = make_input(built, depth="deep")
    assert inp["depth"] == "deep" and inp["lenses"]
    ep = template_episode(inp)
    assert [x["lens_id"] for x in ep["lenses"]] == [x["lens_id"] for x in inp["lenses"]]
    assert ep["question"].endswith("?")
    assert schema_errors(ep) == [] and facts.check_episode(ep, inp) == []
    assert all(len(x["paragraphs"][0].split()) >= 5 for x in ep["lenses"])


def test_template_in_indonesian_and_gue_lo(built):
    for reg in ("aku-kamu", "gue-lo"):
        inp = make_input(built, lang="id") | {"register": reg}
        ep = template_episode(inp)
        assert ep["lenses"] and ep["question"].endswith("?")
        assert facts.check_episode(ep, inp) == [], facts.check_episode(ep, inp)
        blob = json.dumps(ep["lenses"], ensure_ascii=False)
        assert "You " not in blob
        if reg == "gue-lo":
            assert "kamu" not in blob.lower() and [x["lens_id"] for x in ep["lenses"]]  # lens ids are not translated


def test_validator_on_lenses(built):
    inp = make_input(built)
    ep = template_episode(inp)
    ids = [x["lens_id"] for x in ep["lenses"]]

    bad = copy.deepcopy(ep)
    bad["lenses"][0]["lens_id"] = "patterns" if "patterns" not in ids else "small_wins"
    assert any("is not one of INPUT.lenses" in e for e in facts.check_episode(bad, inp))

    bad = copy.deepcopy(ep)
    bad["lenses"].append(copy.deepcopy(bad["lenses"][0]))
    assert any("used twice" in e for e in facts.check_episode(bad, inp))

    bad = copy.deepcopy(ep)
    bad["lenses"] = bad["lenses"][:1]
    assert any("does not tell them" in e for e in facts.check_episode(bad, inp))

    bad = copy.deepcopy(ep)
    del bad["question"]
    assert any(e.startswith("question") and "required" in e for e in facts.check_episode(bad, inp))
    bad["question"] = "Tomorrow starts at the same time."
    assert any("must be a question" in e for e in facts.check_episode(bad, inp))

    bad = copy.deepcopy(ep)
    bad["lenses"][0]["paragraphs"][0] += " You also spent 14h 12m on it, and 4711 tabs."
    errs = facts.check_episode(bad, inp)
    assert any("lenses[0].paragraphs[0]" in e and "14h 12m" in e for e in errs) and any("4711" in e for e in errs)

    bad = copy.deepcopy(ep)
    bad["lenses"][0]["guess"] = "My guess: at 03:33 you were already tired."  # a guess is fact-checked too
    assert any("lenses[0].guess" in e and "03:33" in e for e in facts.check_episode(bad, inp))

    bad = copy.deepcopy(ep)
    bad["lenses"][0]["paragraphs"] = ["Too short."]
    assert any("too thin" in e for e in facts.check_episode(bad, inp))

    # lenses without any in INPUT are refused (a lens is only told when its facts are in INPUT)
    inp2 = {k: v for k, v in inp.items() if k != "lenses"}
    assert any("is not one of INPUT.lenses" in e for e in facts.check_episode(ep, inp2))


def test_own_words_are_quoted_word_for_word(built):
    inp = make_input(built) | {
        "notes_today": [{"time": "12:05", "kind": "text", "text": "Lunch with the team took longer than planned, worth it. I will start the fix earlier tomorrow.", "mood": "positive", "promises": [], "corrections": []}]
    }
    inp["beats"][0] = inp["beats"][0] | {"owner_photos": [{"time": "09:10", "caption": "the standing desk finally arrived"}]}
    ep = template_episode(inp)
    assert [w["source"] for w in ep["in_your_words"]] == ["note", "photo"]
    assert facts.check_episode(ep, inp) == []
    ok = copy.deepcopy(ep)
    ok["in_your_words"] = [
        {"source": "note", "quote": "worth it", "reply": "Then the long lunch was part of the work."},
        {"source": "note", "quote": "Start the fix EARLIER tomorrow", "reply": "Deal: I will hold you to it."},  # case and punctuation do not matter
        {"source": "photo", "quote": "the standing desk finally arrived", "reply": "A new desk, a new first hour."},
    ]
    assert facts.check_episode(ok, inp) == []
    for q, src in (("you promised to quit reddit", "note"), ("worth it", "photo"), ("the standing desk finally arrived", "note")):
        bad = copy.deepcopy(ok)
        bad["in_your_words"] = [{"source": src, "quote": q, "reply": "Fine."}]
        assert any("not word for word" in e for e in facts.check_episode(bad, inp)), (q, src)
    long = copy.deepcopy(ok)
    long["in_your_words"] = [{"source": "note", "quote": inp["notes_today"][0]["text"] * 3, "reply": "Fine."}]
    assert any("longer than" in e for e in facts.check_episode(long, inp))
    # nothing to quote: no quotes
    none = {k: v for k, v in inp.items() if k != "notes_today"}
    for b in none["beats"]:
        b.pop("owner_photos", None)
    assert any("has no note words" in e for e in facts.check_episode(ok, none))


def test_markdown_has_the_new_sections(built):
    inp = make_input(built)
    ep = template_episode(inp)
    ep["in_your_words"] = [{"source": "note", "quote": "worth it", "reply": "Then it was."}]
    ep["lenses"][0]["guess"] = "Maybe the afternoon was quiet on purpose."
    outcome = engine.Outcome(ep, "passed", [], None, 1)
    doc = engine.build_document(ep, outcome, inp, {}, None, "p", "h")
    md = render.markdown(doc)
    for h in ("## In your own words", "## Another way to see today", "## A question to sit with tonight"):
        assert h in md
    assert "*A guess: Maybe the afternoon was quiet on purpose.*" in md and md.index("## Another way") < md.index("## Next time")
    assert doc["depth"] == "standard" and doc["can_go_deeper"] is True
    mdi = render.markdown(doc | {"language": "id"})
    assert "## Cara lain melihat hari ini" in mdi


def test_schema_accepts_ten_acts_and_rejects_bad_lens():
    from pipestory.narrator import engine as e

    inp_ep = {"episode_no": 1, "dek": "x" * 12, "hook": "At 10:31 " + "x" * 20, "previously_on": "x" * 12, "cast": [], "acts": [], "next_time": {"heading": "h", "body": "b", "prediction": "p"}, "learned": ["l"], "title": "Title"}
    act = {"beat_id": "b", "kicker": "k", "heading": "h", "paragraphs": ["p"], "highlights": [], "receipts": []}
    assert e.schema_errors(inp_ep | {"acts": [act] * 12}) == []
    assert e.schema_errors(inp_ep | {"acts": [act] * 13})
    assert e.schema_errors(inp_ep | {"lenses": [{"lens_id": "vibes", "heading": "h", "paragraphs": ["p"], "receipts": []}]})
    assert e.schema_errors(inp_ep | {"lenses": [{"lens_id": "energy", "heading": "h", "paragraphs": ["p"], "receipts": [], "guess": "g"}], "question": "Why so serious now?"}) == []


# ---------------------------------------------------------- Go deeper ------


def test_go_deeper_builds_a_separate_longer_input(built):
    std, deep = make_input(built), make_input(built, depth="deep")
    assert std["depth"] == "standard" and deep["depth"] == "deep"
    assert engine.input_hash(std) != engine.input_hash(deep)  # a new document, not "up to date"
    assert len(deep.get("lenses", [])) >= len(std.get("lenses", []))
    assert "about 10 minutes" in engine.user_message(deep) and "about 6 minutes" in engine.user_message(std)
    q = make_input(built) | {"quiet_day": True}
    assert "minutes" not in engine.user_message(q)


def test_build_episode_deep_end_to_end(home):
    from pipestory.narrator.engine import build_episode

    assert run(home, D27, **quiet) == 0
    std = json.loads((home / "episodes" / f"{D27}.json").read_text(encoding="utf-8"))
    assert std["depth"] == "standard" and std["lenses"] and std["question"] and std["can_go_deeper"]
    res = build_episode(home, D27, depth="deep", log=lambda *_: None, toast=False)
    assert res.action == "generated" and res.doc["depth"] == "deep" and res.doc["validation_status"] == "passed"
    assert len(res.doc["acts"]) >= len(std["acts"]) and len(res.doc["acts"]) <= 10
    again = build_episode(home, D27, depth="deep", log=lambda *_: None, toast=False)
    assert again.action == "unchanged"
    back = build_episode(home, D27, depth="standard", log=lambda *_: None, toast=False)
    assert back.doc["depth"] == "standard"


def test_cli_depth_flag(home, capsys):
    from pipestory.cli import main

    assert run(home, D27, episode=False, **quiet) == 0
    assert main(["episode", "--date", "2026-11-27", "--depth", "deep", "--json", "--no-toast"]) == 0
    doc = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert doc["depth"] == "deep"


def test_provider_limits_for_deep(built):
    from pipestory.narrator.providers import AnthropicProvider, LLMSettings

    s = LLMSettings(provider="anthropic", model="claude-haiku-5-5", base_url="https://api.anthropic.com")
    p = AnthropicProvider(s)
    assert p.request_body([{"role": "system", "content": "s"}, {"role": "user", "content": "u"}], None)["max_tokens"] == 24000
    p.max_tokens = engine.DEEP_MAX_TOKENS
    assert p.request_body([{"role": "system", "content": "s"}, {"role": "user", "content": "u"}], None)["max_tokens"] == 40000
    assert LLMSettings.from_config({"provider": "anthropic"}).timeout_seconds == 300
