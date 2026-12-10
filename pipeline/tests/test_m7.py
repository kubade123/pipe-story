"""M7: episode modes (Data, Portfolio, Learner, Balance): baselines and anomaly
rules, extraction, the portfolio confirm flow, spaced repetition, idempotency,
phone data and notes in every mode, fallback to templates, CLI and export."""

import io
import json
import os
import shutil
import zipfile
from datetime import date, timedelta

import duckdb
import pytest

from pipestory import db, modes
from pipestory.cli import main
from pipestory.config import Paths
from pipestory.modes import balance, common, data, evaluate, extract, learner, portfolio
from pipestory.run import run
from pipestory.simulate import chrome_dir, simulate

D0 = date(2026, 11, 17)
# a week of ordinary days for the baselines, then days with a shape of their own
PLAN = [(D0 + timedelta(days=i), "normal-workday") for i in range(7)] + [
    (date(2026, 11, 24), "late-night"),
    (date(2026, 11, 25), "phone-evening-scroll"),
    (date(2026, 11, 26), "noted-quiet-day"),
    (date(2026, 11, 27), "shipping-day"),
    (date(2026, 11, 28), "fragmented"),
]
SHIP, LATE, PHONE, NOTED, FRAG = date(2026, 11, 27), date(2026, 11, 24), date(2026, 11, 25), date(2026, 11, 26), date(2026, 11, 28)


def _set_home(h):
    os.environ["PIPESTORY_HOME"] = str(h)
    os.environ["PIPESTORY_CHROME_USER_DATA"] = str(chrome_dir(h))


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    old = {k: os.environ.get(k) for k in ("PIPESTORY_HOME", "PIPESTORY_CHROME_USER_DATA")}
    h = tmp_path_factory.mktemp("m7") / "PipeStory"
    for i, (d, sc) in enumerate(PLAN):
        simulate(h, sc, d, seed=i + 1)
        _set_home(h)
        assert run(h, d, force=True, log=lambda *a: None, chrome_dir=chrome_dir(h), ep_opts={"toast": False}) == 0
    yield h
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


@pytest.fixture
def home(built, tmp_path):
    """A private copy of the built days (tests change decisions and caches)."""
    h = tmp_path / "PipeStory"
    shutil.copytree(built, h)
    _set_home(h)
    return h


def q(h, sql, *params):
    con = duckdb.connect(str(Paths(h).db), read_only=True)
    try:
        return con.execute(sql, list(params)).fetchall()
    finally:
        con.close()


def set_llm(h, extra: str):
    p = h / "pipestory.toml"
    text = p.read_text(encoding="utf-8")
    head, _, tail = text.partition("[llm]")
    rest = tail.split("\n[", 1)
    p.write_text(head + "[llm]\n" + extra + "\n" + ("\n[" + rest[1] if len(rest) > 1 else ""), encoding="utf-8")


def cli(args, stdin=None, monkeypatch=None, capsys=None):
    if stdin is not None:
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    rc = main(args)
    out = capsys.readouterr().out.strip().splitlines()
    return rc, json.loads(out[-1])


# ------------------------------------------------------------------ storage --


def test_gold_episodes_key_migrates_to_date_and_mode(tmp_path):
    p = tmp_path / "old.duckdb"
    con = duckdb.connect(str(p))
    con.execute("""CREATE TABLE gold_episodes (story_date DATE PRIMARY KEY, mode VARCHAR, episode_no INTEGER, title VARCHAR, voice VARCHAR,
        episode_json JSON, episode_markdown VARCHAR, validation_status VARCHAR, validation_notes JSON, provider VARCHAR, model VARCHAR,
        prompt_version VARCHAR, input_hash VARCHAR, markdown_path VARCHAR, user_rating INTEGER, starred BOOLEAN, generated_at TIMESTAMP)""")
    con.execute("INSERT INTO gold_episodes (story_date, mode, episode_no, title) VALUES ('2026-11-27', 'story', 1, 'A'), ('2026-11-28', NULL, 2, 'B')")
    con.close()
    c = db.connect(p)
    assert c.execute("SELECT story_date::VARCHAR, mode, episode_no, title FROM gold_episodes ORDER BY 1").fetchall() == [
        ("2026-11-27", "story", 1, "A"), ("2026-11-28", "story", 2, "B")]
    c.execute("INSERT INTO gold_episodes (story_date, mode, episode_no) VALUES ('2026-11-27', 'data', 1)")  # a second row per day
    with pytest.raises(duckdb.ConstraintException):
        c.execute("INSERT INTO gold_episodes (story_date, mode, episode_no) VALUES ('2026-11-27', 'data', 1)")
    c.close()
    db.connect(p).close()  # migrating twice is a no-op


def test_only_story_is_built_in_the_morning_and_modes_do_not_disturb_it(home):
    assert q(home, "SELECT DISTINCT mode FROM gold_episodes") == [("story",)]
    assert not (Paths(home).episodes / "modes").exists()
    for m in modes.MODES:
        modes.show(home, SHIP, m, log=lambda *a: None)
    rows = dict(q(home, "SELECT mode, episode_no FROM gold_episodes WHERE story_date = ?", SHIP))
    assert set(rows) == {"story", "data", "portfolio", "learner", "balance"} and len(set(rows.values())) == 1
    idx = json.loads((Paths(home).episodes / "index.json").read_text(encoding="utf-8"))["episodes"]
    assert len(idx) == len(PLAN) and all(e["file"].count(".") == 1 for e in idx)  # the index lists stories only
    assert modes.available(home, SHIP) == ["story", "data", "portfolio", "learner", "balance"]
    assert modes.available(home, LATE) == ["story"]
    # renumbering after a backfill keeps the modes' episode numbers in step
    simulate(home, "quiet-day", D0 - timedelta(days=1), seed=99)
    assert run(home, D0 - timedelta(days=1), force=True, log=lambda *a: None, chrome_dir=chrome_dir(home), ep_opts={"toast": False}) == 0
    rows = dict(q(home, "SELECT mode, episode_no FROM gold_episodes WHERE story_date = ?", SHIP))
    assert set(rows.values()) == {[d for d, _ in PLAN].index(SHIP) + 2}


# --------------------------------------------------------------------- data --


def test_anomaly_rules():
    assert data.anomaly("dur", 30, 400, [300] * 7, [300, 310, 290, 305, 295, 300]) == {"rule": "A", "direction": "high", "vs": "30d"}
    assert data.anomaly("dur", 30, 320, [300] * 7, [300, 310, 290, 305, 295, 300]) is None  # below the 30-minute floor
    assert data.anomaly("count", 10, 5, [40, 42, 38], [40, 42, 38]) == {"rule": "B", "direction": "low", "vs": "7d"}  # too few days for A
    assert data.anomaly("count", 10, 55, [40, 42], [40, 42]) is None  # too few days for anything
    assert data.anomaly("dur", 30, 45, [0, 0, 0], [0, 0, 0]) == {"rule": "C", "direction": "first", "vs": "30d"}
    assert data.anomaly("clock", 30, 45, [0, 0, 0], [0, 0, 0]) is None


def test_data_baselines_and_anomalies(home):
    doc = modes.build_mode(home, LATE, "data", log=lambda *a: None)
    by = {m["key"]: m for m in doc["metrics"]}
    assert by["screen"]["days_7d"] == 7 and by["screen"]["days_30d"] == 7
    workdays = [json.loads(r[0])["totals"]["screen_sec"] / 60 for r in q(home, "SELECT metrics_json FROM gold_daily_metrics WHERE story_date < ? ORDER BY 1", LATE)]
    assert by["screen"]["avg_7d"] == data.fmt_dur(sum(workdays) / 7 * 60)
    assert by["after_23"]["anomaly"]["direction"] == "first"  # a first late night after a week of none
    assert by["last"]["anomaly"]["direction"] == "high"  # the last activity: well after midnight
    assert "after_23" in doc["anomalies"]
    assert by["last"]["today"] > "00:00" and by["first"]["kind"] == "clock"
    # charts: 24 hours from the day start, a 30-day trend ending today, top apps
    ch = doc["charts"]
    assert len(ch["hourly"]) == 24 and ch["hourly"][0]["hour"] == 4
    assert ch["trend"][-1]["date"] == LATE.isoformat() and len(ch["trend"]) == 30 and ch["trend"][0]["screen_min"] is None
    assert ch["apps"] and ch["apps"][0]["minutes"] > 0
    assert doc["commentary"] and doc["validation_status"] == "passed" and doc["voice"] == "roast"


def test_data_with_phone_counts_phone_time(home):
    doc = modes.build_mode(home, PHONE, "data", log=lambda *a: None)
    by = {m["key"]: m for m in doc["metrics"]}
    assert by["phone"]["device"] == "phone" and by["phone"]["today_value"] >= 240
    assert by["phone"]["anomaly"]["direction"] == "first"
    assert any(h["phone_min"] for h in doc["charts"]["hourly"]) and doc["charts"]["phone_apps"]


def test_data_commentary_is_fact_checked(home):
    set_llm(home, 'provider = "fake"\nfake_mode = "invalid"')
    doc = modes.build_mode(home, LATE, "data", log=lambda *a: None)
    assert doc["validation_status"] == "template" and doc["model"] == "template"
    assert any("03:33" in n or "7h 13m" in n for n in doc["validation_notes"])
    assert "03:33" not in doc["commentary"] and "7h 13m" not in doc["commentary"] and "usual" in doc["commentary"]
    set_llm(home, 'provider = "fake"\nfake_mode = "invalid_once"')
    assert modes.build_mode(home, LATE, "data", force=True, log=lambda *a: None)["validation_status"] == "retried"
    set_llm(home, 'provider = "fake"\nfake_mode = "error"')
    doc = modes.build_mode(home, LATE, "data", force=True, log=lambda *a: None)
    assert doc["validation_status"] == "template" and "fail" in doc["fallback_reason"]


def test_cloud_storyteller_needs_allow_and_approval(home):
    set_llm(home, 'provider = "anthropic"\nmodel = "claude-haiku-5-5"\nallow_cloud = false')
    doc = modes.build_mode(home, LATE, "data", log=lambda *a: None)
    assert doc["validation_status"] == "template" and "not allowed" in doc["fallback_reason"]
    pay = sorted((Paths(home).prompt_logs / LATE.isoformat()).glob("*-mode-data-payload.json"))[-1]
    assert json.loads(pay.read_text(encoding="utf-8"))["leaves_this_pc"] is True  # logged, never sent


# ---------------------------------------------------------------- portfolio --


def test_portfolio_candidates_precision_on_labelled_day(home):
    doc = modes.build_mode(home, SHIP, "portfolio", log=lambda *a: None)
    labels = json.loads((home / "simulate" / f"{SHIP}.json").read_text(encoding="utf-8"))["labels"]
    s = evaluate.portfolio(doc["entries"], labels)
    assert s["precision"] == 1.0 and s["recall"] == 1.0 and not s["noise_hits"], s
    kinds = sorted(e["kind"] for e in doc["entries"])
    assert kinds == ["new_file", "note", "project"]
    proj = next(e for e in doc["entries"] if e["kind"] == "project")
    assert "push" in proj["signals"] and "SQL" in next(e for e in doc["entries"] if e["kind"] == "new_file")["skills"]
    assert all(e["status"] == "pending" for e in doc["entries"]) and doc["counts"]["pending"] == 3
    assert q(home, "SELECT count(*) FROM gold_portfolio_entries") == [(0,)]  # nothing enters without the owner
    # silver behind it
    kinds = {r[0] for r in q(home, "SELECT kind FROM silver_work_items WHERE story_date = ?", SHIP)}
    assert kinds == {"project", "file", "signal"}


def test_portfolio_confirm_edit_reject_undo(home):
    doc = modes.build_mode(home, SHIP, "portfolio", log=lambda *a: None)
    ids = {e["kind"]: e["candidate_id"] for e in doc["entries"]}
    by = {e["candidate_id"]: e for e in doc["entries"]}
    portfolio.decide(home, SHIP, ids["project"], "confirm", candidate=by[ids["project"]])
    e = portfolio.decide(home, SHIP, ids["new_file"], "confirm", title="Wrote the QUALIFY dedupe query", skills=["SQL", "DuckDB"], candidate=by[ids["new_file"]])
    assert e["edited"] and e["title"] == "Wrote the QUALIFY dedupe query" and e["skills"] == ["SQL", "DuckDB"]
    portfolio.decide(home, SHIP, ids["note"], "reject", candidate=by[ids["note"]])
    con = db.connect(Paths(home).db)
    assert portfolio.sync_gold(con, home) == 2
    con.close()
    assert {r[0] for r in q(home, "SELECT title FROM gold_portfolio_entries")} == {"Wrote the QUALIFY dedupe query", by[ids["project"]]["title"]}
    # a rebuild (new words) keeps the owner's decisions: ids are stable
    again = modes.build_mode(home, SHIP, "portfolio", force=True, log=lambda *a: None)
    st = {e["candidate_id"]: e["status"] for e in again["entries"]}
    assert st == {ids["project"]: "confirmed", ids["new_file"]: "confirmed", ids["note"]: "rejected"}
    assert again["counts"] == {"pending": 0, "confirmed": 2, "rejected": 1}
    assert next(e for e in again["entries"] if e["kind"] == "new_file")["confirmed"]["title"] == "Wrote the QUALIFY dedupe query"
    portfolio.decide(home, SHIP, ids["note"], "undo")
    assert modes.overlay(home, again)["counts"]["pending"] == 1
    with pytest.raises(ValueError):
        portfolio.decide(home, SHIP, ids["note"], "confirm", title="  ", candidate={"kind": "note"})


def test_portfolio_rollup_uses_confirmed_entries_only(home):
    doc = modes.build_mode(home, SHIP, "portfolio", log=lambda *a: None)
    cfg = modes.Config.load(home)
    empty = portfolio.rollup(home, cfg, "week", "2026-W48", "roast", "en", log=lambda *a: None)
    assert empty["count"] == 0 and empty["bullets"] == [] and empty["linkedin"] == ""
    e = doc["entries"][0]
    portfolio.decide(home, SHIP, e["candidate_id"], "confirm", candidate=e)
    r = portfolio.rollup(home, cfg, "week", "2026-W48", "roast", "en", log=lambda *a: None)
    assert r["count"] == 1 and r["bullets"] and r["linkedin"] and r["validation_status"] == "passed"
    assert portfolio.rollup(home, cfg, "week", "2026-W48", "roast", "en", log=lambda *a: None)["generated_at"] == r["generated_at"]  # cached
    set_llm(home, 'provider = "none"')
    cfg = modes.Config.load(home)
    t = portfolio.rollup(home, cfg, "month", "2026-11", "roast", "en", log=lambda *a: None)
    assert t["writer"] == "template" and e["title"] in t["bullets"][0] and "#" in t["linkedin"]
    with pytest.raises(ValueError):
        portfolio.rollup(home, cfg, "year", "2026", "roast", "en")


def test_portfolio_template_words_pass_their_own_checks(home):
    con = db.connect(Paths(home).db)
    try:
        notes, _ = common.notes_of_day(con, modes.Config.load(home), SHIP)
        cands = portfolio.candidates(con, SHIP, notes)
    finally:
        con.close()
    inp = {"mode": "portfolio", "candidates": cands}
    assert portfolio.check(portfolio.template(cands, "en"), inp) == []
    assert "Mengerjakan" in portfolio.template(cands, "id")["entries"][0]["title"]


# ------------------------------------------------------------------ learner --


def test_learner_topics_sources_and_ratio(home):
    doc = modes.build_mode(home, SHIP, "learner", log=lambda *a: None)
    labels = json.loads((home / "simulate" / f"{SHIP}.json").read_text(encoding="utf-8"))["labels"]
    s = evaluate.learner(doc["topics"], labels)
    assert s["precision"] == 1.0 and s["recall"] == 1.0 and not s["noise_hits"], s
    assert set(doc["sources"]) == {"stackoverflow.com", "docs.python.org", "youtube.com"}
    assert 0 < doc["learning"]["learning_pct"] < 50 and doc["learning"]["doing_sec"] > doc["learning"]["learning_sec"]
    assert all(x.get("til") and x.get("question") for x in doc["topics"])
    assert {k["skill"] for k in doc["skills"]} >= {"SQL", "Python"}
    assert doc["streak"]["days"] >= 1
    assert len(doc["review"]["tomorrow"]) == learner.MAX_QUESTIONS and doc["review"]["due"] == []


def test_spaced_repetition_next_day_and_boxes(home):
    modes.build_mode(home, SHIP, "learner", log=lambda *a: None)
    nxt = SHIP + timedelta(days=1)
    due = learner.due(home, nxt)
    assert len(due) == learner.MAX_QUESTIONS and all(c["from_date"] == SHIP.isoformat() for c in due)
    assert learner.due(home, SHIP) == []  # never on the day it was learned
    a, b, c = (x["card_id"] for x in due)
    x = learner.answer(home, a, "remembered", nxt)
    assert x["box"] == 1 and x["due"] == (nxt + timedelta(days=3)).isoformat()
    assert learner.answer(home, b, "forgot", nxt)["due"] == (nxt + timedelta(days=1)).isoformat()
    assert learner.answer(home, c, "skip", nxt)["box"] == 0
    assert learner.due(home, nxt) == []  # answered today
    assert {d["card_id"] for d in learner.due(home, nxt + timedelta(days=1))} == {b, c}
    on = nxt
    for _ in range(len(learner.INTERVALS) - 1):
        card = learner.load_cards(home)[a]
        on = date.fromisoformat(card["due"])
        card = learner.answer(home, a, "remembered", on)
    assert card["retired"] and a not in {d["card_id"] for d in learner.due(home, on + timedelta(days=60))}
    # the learner page of the next day shows (and the file keeps) what was answered
    page = modes.build_mode(home, FRAG, "learner", log=lambda *a: None)
    assert page["review"]["due"] == [] and {r["card_id"] for r in page["review"]["answered"]} == {a, b, c}
    assert {r["card_id"] for r in modes.build_mode(home, FRAG + timedelta(days=0), "learner", log=lambda *a: None)["review"]["answered"]} == {a, b, c}
    # rebuilding the source day does not reset progress
    modes.build_mode(home, SHIP, "learner", force=True, log=lambda *a: None)
    assert learner.load_cards(home)[a]["retired"]
    with pytest.raises(ValueError):
        learner.answer(home, "rv-nope", "skip", nxt)


def test_learning_streak(home):
    modes.build_mode(home, FRAG, "learner", log=lambda *a: None)
    con = db.connect(Paths(home).db)
    try:
        con.execute("DELETE FROM silver_learning_topics")
        for d in (SHIP - timedelta(days=2), SHIP - timedelta(days=1), SHIP, SHIP + timedelta(days=3)):
            con.execute("INSERT INTO silver_learning_topics VALUES (?, 'x', 'x', 'web', 's', 60, 1, '10:00', '[]')", [d])
        assert learner.streak(con, SHIP) == {"days": 3, "longest": 3, "learning_days_30": 3}
        assert learner.streak(con, SHIP + timedelta(days=1))["days"] == 0
    finally:
        con.close()


def test_topic_titles_and_learning_sites():
    assert extract.topic_of("Partition pruning - Stack Overflow") == "Partition pruning"
    assert extract.topic_of("zoneinfo — IANA time zone support — Python 3.13 documentation - Google Chrome") == "zoneinfo"
    assert extract.is_learning("docs.python.org", "x", []) and extract.is_learning("stackoverflow.com", "x", [])
    assert extract.is_learning("intranet.example", "x", ["intranet.example"])
    assert not extract.is_learning("reddit.com", "x", []) and not extract.is_learning("youtube.com", "Funny cats", [])
    assert extract.is_learning("youtube.com", "Kafka explained in 10 minutes", [])
    assert extract.skills_for("Window functions in DuckDB", ["x.sql"]) == ["SQL", "DuckDB"]


# ------------------------------------------------------------------ balance --


def test_balance_rules_and_late_nights(home):
    doc = modes.build_mode(home, LATE, "balance", log=lambda *a: None)
    assert "late_night" in doc["rules"] and "long_stretch" in doc["rules"]
    assert doc["breaks"] >= 1 and doc["late_nights_7d"] == 1 and doc["stretch_from"]
    assert [s["rule_id"] for s in doc["suggestions"]] == doc["rules"]
    frag = modes.build_mode(home, FRAG, "balance", log=lambda *a: None)
    assert frag["fragmented_hours"] >= 2 and "fragmented" in frag["rules"]
    ph = modes.build_mode(home, PHONE, "balance", log=lambda *a: None)
    assert ph["phone"] and "phone_late" in ph["rules"]


def test_balance_is_never_preachy_and_softens_roast(home):
    inp = {"rules": [{"rule_id": "late_night"}], "day": {"after_23": "2h"}}
    errs = balance.check({"reflection": "Late again.", "suggestions": [{"rule_id": "late_night", "text": "You should go to bed earlier."}]}, inp)
    assert any("preachy" in e for e in errs)
    assert balance.check({"reflection": "Late again.", "suggestions": [{"rule_id": "late_night", "text": "Maybe an earlier night could feel good."}]}, inp) == []
    doc = modes.build_mode(home, NOTED, "balance", log=lambda *a: None) if modes.build_mode else None
    # the noted quiet day has a low note: Roast is softened, in the prompt and in the template
    assert doc["softened"] is True
    pay = sorted((Paths(home).prompt_logs / NOTED.isoformat()).glob("*-mode-balance-payload.json"))
    if pay:
        body = json.dumps(json.loads(pay[-1].read_text(encoding="utf-8")))
        assert "drop the teasing" in body
    assert balance.template({"rules": [], "stretch": "1h", "after_23": "0m", "breaks": 1, "fragmented_hours": 0, "phone_after_23": None,
                             "screen": "1h", "focus_pct": 50}, "en", True)["reflection"].startswith("A heavy day")


def test_balance_can_be_hidden(home):
    with (home / "pipestory.toml").open("a", encoding="utf-8") as f:
        f.write("\n[modes]\nshow_balance = false\n")
    with pytest.raises(modes.ModeError):
        modes.build_mode(home, LATE, "balance", log=lambda *a: None)


# -------------------------------------------------------- notes, phone, ids --


def test_notes_feed_every_mode(home):
    for m in modes.MODES:
        doc = modes.build_mode(home, SHIP, m, log=lambda *a: None)
        assert doc["notes_used"] == 1, m
    pays = list((Paths(home).prompt_logs / SHIP.isoformat()).glob("*-mode-*-payload.json"))
    assert len(pays) >= 4
    for p in pays:
        assert "QUALIFY filters window results" in p.read_text(encoding="utf-8"), p.name


def test_idempotent_cached_stale_and_voice(home):
    # the last simulated day: its Chrome history is still in the home, so a rebuild sees the same input
    assert modes.peek(home, FRAG, "data") is None  # nothing built yet: peek never builds
    a = modes.show(home, FRAG, "data", log=lambda *a: None)
    assert a["action"] == "generated"
    assert modes.peek(home, FRAG, "data")["generated_at"] == a["generated_at"]
    b = modes.show(home, FRAG, "data", log=lambda *a: None)
    assert b["action"] == "cached" and b["generated_at"] == a["generated_at"]
    assert modes.build_mode(home, FRAG, "data", log=lambda *a: None)["action"] == "unchanged"
    # rebuilding the day marks the page stale; the next open checks it and keeps it (same input)
    assert run(home, FRAG, force=True, log=lambda *a: None, chrome_dir=chrome_dir(home), ep_opts={"toast": False}) == 0
    assert json.loads(modes.mode_file(home, FRAG, "data").read_text(encoding="utf-8"))["stale"] is True
    assert modes.peek(home, FRAG, "data") is None  # stale: only show() re-checks it
    c = modes.show(home, FRAG, "data", log=lambda *a: None)
    assert c["action"] == "unchanged" and c["generated_at"] == a["generated_at"]
    assert "stale" not in json.loads(modes.mode_file(home, FRAG, "data").read_text(encoding="utf-8"))
    # the story switches voice: the page follows it
    from pipestory.narrator.engine import build_episode

    build_episode(home, FRAG, voice="noir", toast=False, log=lambda *a: None)
    d = modes.show(home, FRAG, "data", log=lambda *a: None)
    assert d["action"] == "generated" and d["voice"] == "noir"
    assert modes.build_mode(home, FRAG, "data", force=True, log=lambda *a: None)["action"] == "generated"


def test_indonesian_templates(home):
    with (home / "pipestory.toml").open("a", encoding="utf-8") as f:
        f.write('\n[language]\nstories = "id"\n')
    set_llm(home, 'provider = "none"')
    doc = modes.build_mode(home, LATE, "balance", log=lambda *a: None)
    assert doc["language"] == "id" and "jeda" in doc["reflection"]
    assert modes.build_mode(home, LATE, "data", log=lambda *a: None)["metrics"][0]["label"] == "Waktu layar"


def test_day_without_data_is_refused(home):
    with pytest.raises(modes.ModeError):
        modes.build_mode(home, date(2026, 12, 25), "data", log=lambda *a: None)
    with pytest.raises(modes.ModeError):
        modes.build_mode(home, SHIP, "astrology", log=lambda *a: None)


# --------------------------------------------------------------- CLI, export --


def test_cli_modes_portfolio_learner(home, capsys, monkeypatch):
    rc, doc = cli(["mode", "show", "--date", SHIP.isoformat(), "--mode", "portfolio"], capsys=capsys)
    assert rc == 0 and doc["mode"] == "portfolio"
    cid = doc["entries"][0]["candidate_id"]
    rc, res = cli(["portfolio", "decide", "--date", SHIP.isoformat(), "--id", cid, "--decision", "confirm", "--stdin"],
                  stdin=json.dumps({"title": "Shipped the dedupe fix", "skills": ["SQL"]}), monkeypatch=monkeypatch, capsys=capsys)
    assert rc == 0 and res["entry"]["status"] == "confirmed" and res["confirmed_total"] == 1
    page = json.loads(modes.mode_file(home, SHIP, "portfolio").read_text(encoding="utf-8"))
    assert page["counts"]["confirmed"] == 1  # the cached file carries the decision (the phone reads it)
    rc, res = cli(["portfolio", "decide", "--date", SHIP.isoformat(), "--id", "pf-nope"], capsys=capsys)
    assert rc == 2 and not res["ok"]
    rc, lst = cli(["portfolio", "list"], capsys=capsys)
    assert [e["title"] for e in lst["entries"]] == ["Shipped the dedupe fix"]
    rc, r = cli(["portfolio", "rollup", "--week", "2026-W48"], capsys=capsys)
    assert rc == 0 and r["count"] == 1
    cli(["mode", "show", "--date", SHIP.isoformat(), "--mode", "learner"], capsys=capsys)
    nxt = (SHIP + timedelta(days=1)).isoformat()
    rc, due = cli(["learner", "due", "--on", nxt], capsys=capsys)
    assert rc == 0 and len(due["due"]) == 3
    rc, res = cli(["learner", "answer", "--card", due["due"][0]["card_id"], "--result", "remembered", "--on", nxt], capsys=capsys)
    assert rc == 0 and res["card"]["box"] == 1
    rc, lst = cli(["mode", "list", "--date", SHIP.isoformat()], capsys=capsys)
    assert lst["modes"] == ["story", "portfolio", "learner"]
    rc, res = cli(["mode", "regenerate", "--date", SHIP.isoformat(), "--mode", "data"], capsys=capsys)
    assert rc == 0 and res["action"] == "generated"


def test_export_carries_portfolio_cards_and_pages(home):
    from pipestory import lookback

    doc = modes.build_mode(home, SHIP, "portfolio", log=lambda *a: None)
    e = doc["entries"][0]
    portfolio.decide(home, SHIP, e["candidate_id"], "confirm", candidate=e)
    modes.build_mode(home, SHIP, "learner", log=lambda *a: None)
    r = lookback.export(home, D0, FRAG, "json")
    with zipfile.ZipFile(r["path"]) as z:
        names = set(z.namelist())
        assert {"portfolio.json", "review-cards.json", f"modes/{SHIP}.portfolio.json", f"modes/{SHIP}.learner.json"} <= names
        assert [x["title"] for x in json.loads(z.read("portfolio.json"))] == [e["title"]]
    r = lookback.export(home, D0, FRAG, "md")
    with zipfile.ZipFile(r["path"]) as z:
        assert e["title"] in z.read("portfolio.md").decode() and "Portfolio" in z.read("index.md").decode()
    r = lookback.export(home, D0, FRAG, "pdf")
    assert r["pages"] > len(PLAN)


def test_markdown_of_every_mode(home):
    for m in modes.MODES:
        md = q(home, "SELECT episode_markdown FROM gold_episodes WHERE story_date = ? AND mode = ?", SHIP, m) if False else None
        doc = modes.build_mode(home, SHIP, m, log=lambda *a: None)
        md = modes.markdown(doc)
        assert md.startswith(f"## {m.capitalize()}") and len(md.splitlines()) >= 2


def test_settings_save_modes(tmp_path):
    from pipestory import settings

    h = tmp_path / "PS"
    vals = settings.show(h)["values"]
    assert vals["modes"] == {"show_balance": True, "learning_domains": []}
    vals["modes"] = {"show_balance": False, "learning_domains": ["wiki.example.com", "*.course.example"]}
    assert settings.save(h, vals)["ok"]
    cfg = modes.Config.load(h)
    assert common.mode_settings(cfg) == {"show_balance": False, "learning_domains": ["wiki.example.com", "*.course.example"]}
    vals["modes"]["learning_domains"] = ["not a site!"]
    assert "modes.learning_domains" in settings.save(h, vals)["errors"]


def test_modes_follow_a_custom_soul_and_its_language(home):
    """A day told by the owner's storyteller (soul): every mode uses its tone block, its
    language (Indonesian here) and its never-mention words; durations are Indonesian."""
    from pipestory import souls

    senja = {"name": "Mbak Senja", "description": "Penyiar radio senja", "personality": "Hangat, pelan, sedikit nostalgia.",
             "avoid_topics": ["gaji"], "emoji": False, "language": "id"}
    assert souls.save(home, senja)["ok"]
    for m in modes.MODES:
        doc = modes.build_mode(home, LATE, m, voice="mbak-senja", log=lambda *a: None)
        assert doc["voice"] == "mbak-senja" and doc["soul"]["name"] == "Mbak Senja" and doc["language"] == "id", m
    data_doc = modes.build_mode(home, LATE, "data", voice="mbak-senja", log=lambda *a: None)
    screen = next(x for x in data_doc["metrics"] if x["key"] == "screen")
    assert " j " in screen["today"] or screen["today"].endswith(" j") or screen["today"].endswith(" m"), screen["today"]  # "7 j 9 m"
    assert data_doc["metrics"][0]["label"] == "Waktu layar"
    pay = sorted((Paths(home).prompt_logs / LATE.isoformat()).glob("*-mode-data-payload.json"))[-1].read_text(encoding="utf-8")
    assert "CUSTOM STORYTELLER" in pay and "Mbak Senja" in pay and "gaji" in pay and " jam" in pay
    # the soul's text changing rewrites the page; the same soul keeps it
    assert modes.build_mode(home, LATE, "data", voice="mbak-senja", log=lambda *a: None)["action"] == "unchanged"
    assert souls.save(home, senja | {"personality": "Ceria dan cepat."}, "mbak-senja")["ok"]
    assert modes.build_mode(home, LATE, "data", voice="mbak-senja", log=lambda *a: None)["action"] == "generated"
    # an unknown storyteller falls back to the default voice instead of failing the page
    assert modes.build_mode(home, LATE, "balance", voice="nobody-here", log=lambda *a: None)["voice"] == "roast"


# ------------------------------------------- review questions from notes --


@pytest.mark.parametrize("sentence,topic,question,answer", [
    ("Today I learned that QUALIFY filters window results in DuckDB.", "QUALIFY filters window results in DuckDB",
     "Fill the gap: QUALIFY filters ___ in DuckDB", "window results"),
    ("TIL: dbt snapshots keep history.", "dbt snapshots keep history", "Fill the gap: dbt snapshots ___", "keep history"),
    ("Finally I figured out how partition pruning works.", "how partition pruning works",
     "You noted: “how partition pruning works”. Can you explain it in your own words?", "how partition pruning works"),
])
def test_til_notes_become_proper_questions_en(sentence, topic, question, answer):
    assert extract.til_statement(sentence) == topic
    card = learner.template_card({"kind": "note", "topic": topic, "source": "note"}, SHIP, "en")
    assert card == {"til": f"In your words: {topic}.", "question": question, "answer": answer}
    assert not card["question"].endswith(". about?") and "Today I learned" not in card["question"]


def test_til_notes_become_proper_questions_id():
    topic = extract.til_statement("Hari ini aku belajar bahwa QUALIFY menyaring hasil window di DuckDB.")
    assert topic == "QUALIFY menyaring hasil window di DuckDB"
    assert extract.til_statement("Baru tahu kalau DuckDB bisa baca parquet langsung.") == "DuckDB bisa baca parquet langsung"
    card = learner.template_card({"kind": "note", "topic": topic, "source": "note"}, SHIP, "id")
    assert card["question"] == "Isi bagian yang kosong: QUALIFY menyaring ___ di DuckDB" and card["answer"] == "hasil window"
    assert card["til"] == "Dengan kata-katamu: QUALIFY menyaring hasil window di DuckDB."


def test_review_card_from_a_til_note_without_llm(home):
    """Template fallback (no storyteller): the note's card and tomorrow's question read properly."""
    set_llm(home, 'provider = "none"')
    doc = modes.build_mode(home, SHIP, "learner", log=lambda *a: None)
    note = next(x for x in doc["topics"] if x["kind"] == "note")
    assert (note["topic"], note["question"], note["answer"]) == ("QUALIFY filters window results", "Fill the gap: QUALIFY filters ___", "window results")
    for c in learner.due(home, SHIP + timedelta(days=1)):
        assert not c["question"].endswith(". about?") and "Today I learned" not in c["question"] and "Today I learned" not in c["topic"]
    # a storyteller that wraps the note's sentence into a question is rejected
    errs = learner.check({"cards": [{"topic_id": note["topic_id"], "til": "x" * 10, "question": "What is Today I learned that X. about?", "answer": "y"}]},
                         {"topics": [{"topic_id": note["topic_id"]}]})
    assert any("ask about the idea" in e for e in errs)


def test_a_til_note_counts_for_the_streak_and_later_pages_follow(home):
    """A day whose only learning is a 'Today I learned' note is a learning day (0 minutes,
    1 topic); rebuilding it refreshes the cached pages of the days after it."""
    modes.build_mode(home, FRAG, "learner", log=lambda *a: None)
    from pipestory import notes as notes_mod

    con = db.connect(Paths(home).db)
    try:
        con.execute("DELETE FROM silver_learning_topics")
    finally:
        con.close()
    simulate(home, "quiet-day", FRAG + timedelta(days=1), seed=7)
    nd = FRAG + timedelta(days=1)
    notes_mod.add(home, nd, "text", text="Today I learned that window functions run after WHERE.")
    assert run(home, nd, force=True, log=lambda *a: None, chrome_dir=chrome_dir(home), ep_opts={"toast": False}) == 0
    page = modes.show(home, nd, "learner", log=lambda *a: None)
    assert page["learning"]["learning_sec"] == 0 and [x["kind"] for x in page["topics"]] == ["note"]
    assert page["streak"]["days"] >= 1
    # an earlier day rebuilt -> later pages are stale and recomputed on open
    assert run(home, FRAG, force=True, log=lambda *a: None, chrome_dir=chrome_dir(home), ep_opts={"toast": False}) == 0
    assert json.loads(modes.mode_file(home, nd, "learner").read_text(encoding="utf-8")).get("stale") is True


def test_data_shows_no_average_before_three_days(tmp_path, monkeypatch):
    h = tmp_path / "PS"
    monkeypatch.setenv("PIPESTORY_HOME", str(h))
    for i, sc in enumerate(["normal-workday", "normal-workday", "late-night"]):
        d = D0 + timedelta(days=i)
        simulate(h, sc, d, seed=i + 1)
        _set_home(h)
        assert run(h, d, force=True, log=lambda *a: None, chrome_dir=chrome_dir(h), ep_opts={"toast": False}) == 0
    doc = modes.build_mode(h, D0 + timedelta(days=2), "data", log=lambda *a: None)
    assert all(m["avg_7d"] is None and m["avg_30d"] is None and m.get("change_7d_pct") is None for m in doc["metrics"])
    assert doc["baseline_days"]["7d"] == 2 and not doc["anomalies"]


ENGLISH = {"today", "well", "usual", "your", "you", "was", "while", "about", "the", "longest", "breaks"}


def test_indonesian_template_words_have_no_english(home):
    with (home / "pipestory.toml").open("a", encoding="utf-8") as f:
        f.write('\n[language]\nstories = "id"\n')
    set_llm(home, 'provider = "none"')
    import re as _re

    for d in (LATE, PHONE, NOTED, FRAG):
        texts = []
        for m in modes.MODES:
            doc = modes.build_mode(home, d, m, log=lambda *a: None)
            assert doc["language"] == "id" and doc["validation_status"] == "template"
            if m == "data":
                texts.append(doc["commentary"])
            elif m == "balance":
                texts += [doc["reflection"]] + [s["text"] for s in doc["suggestions"]]
            elif m == "portfolio":
                texts += [e["summary"] for e in doc["entries"] if e["kind"] != "note"]
        for text in texts:
            hits = {w for w in _re.findall(r"[a-z]+", text.lower()) if w in ENGLISH}
            assert not hits, (d, text, hits)


def test_review_card_heading_does_not_give_the_answer_away(home):
    """The card's heading is a short label (a skill, the site, else 'your note'); the
    note's sentence, which contains the answer, is only shown with the answer."""
    assert learner.card_label({"skills": ["DuckDB"], "kind": "note"}) == "DuckDB"
    assert learner.card_label({"skills": ["SQL", "DuckDB"], "kind": "note"}) == "DuckDB"
    assert learner.card_label({"skills": [], "kind": "web", "source": "stackoverflow.com"}) == "stackoverflow.com"
    assert learner.card_label({"skills": [], "kind": "note"}) is None
    for sentence in ("Today I learned that QUALIFY filters window results in DuckDB.", "Hari ini aku belajar bahwa QUALIFY menyaring hasil window di DuckDB."):
        stmt = extract.til_statement(sentence)
        card = learner.template_card({"kind": "note", "topic": stmt, "source": "note"}, SHIP, "en")
        label = learner.card_label({"skills": extract.skills_for(stmt), "kind": "note"})
        assert label == "DuckDB" and card["answer"] not in label and card["answer"] not in card["question"]
    modes.build_mode(home, SHIP, "learner", log=lambda *a: None)
    page = modes.build_mode(home, FRAG, "learner", log=lambda *a: None)
    for c in page["review"]["due"]:
        assert "label" in c and (c["label"] is None or c["answer"] not in c["label"])
    # a card stored before labels existed gets one when it is shown
    store = learner.load_cards(home)
    for c in store.values():
        c.pop("label", None)
    learner.save_cards(home, store)
    assert all("label" in c for c in modes.overlay(home, page)["review"]["due"])
