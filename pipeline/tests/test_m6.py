"""M6: on this day, week/month summaries, proud-moments shelf, seasons, export."""

import json
import zipfile
from datetime import date

import pytest

from pipestory import lookback as lb
from pipestory.cli import main
from pipestory.run import run
from pipestory.simulate import chrome_dir, simulate

DAYS = [(date(2026, 11, 24), "normal-workday"), (date(2026, 11, 25), "rabbit-hole-morning"), (date(2026, 11, 26), "noted-quiet-day"),
        (date(2026, 11, 27), "screenshot-day"), (date(2025, 11, 27), "late-night")]


@pytest.fixture(scope="module")
def year_home(tmp_path_factory):
    import os

    h = tmp_path_factory.mktemp("lb") / "PipeStory"
    old = os.environ.get("PIPESTORY_HOME")
    os.environ["PIPESTORY_HOME"] = str(h)
    for d, sc in DAYS:
        simulate(h, sc, d, 1)
        assert run(h, d, force=True, log=lambda *a: None, chrome_dir=chrome_dir(h), ep_opts={"toast": False}) == 0
    yield h
    if old is None:
        os.environ.pop("PIPESTORY_HOME", None)
    else:
        os.environ["PIPESTORY_HOME"] = old


def test_on_this_day(year_home):
    got = lb.on_this_day(year_home, date(2026, 11, 27))
    assert [(g["date"], g["years_ago"]) for g in got] == [("2025-11-27", 1)]
    assert lb.on_this_day(year_home, date(2026, 11, 24)) == []


def test_stars_and_shelf(year_home):
    lb.star(year_home, date(2026, 11, 25))
    lb.star(year_home, date(2026, 11, 27), "2026-11-27-setup")
    lb.star(year_home, date(2026, 11, 27), "2026-11-27-nope")  # an act that does not exist is not shown
    shelf = lb.shelf(year_home)
    assert [(s["date"], s["beat_id"]) for s in shelf] == [("2026-11-27", "2026-11-27-setup"), ("2026-11-25", None)]
    assert shelf[0]["heading"] and shelf[0]["time"] and shelf[1]["title"]
    assert lb.stars_for(year_home, date(2026, 11, 27))["acts"] == ["2026-11-27-nope", "2026-11-27-setup"]
    lb.star(year_home, date(2026, 11, 27), "2026-11-27-nope", on=False)
    assert lb.stars_for(year_home, date(2026, 11, 27))["acts"] == ["2026-11-27-setup"]


def test_periods_and_summaries(year_home):
    p = lb.periods(year_home)
    assert p["weeks"][0] == {"key": "2026-W48", "episodes": 4} and {"key": "2025", "episodes": 1} in p["years"]
    w = lb.summary(year_home, "week", "2026-W48")
    assert w["episode_count"] == 4 and w["writer"] == "template" and w["title"] and w["arc"]
    assert w["best_focus"]["longest_focus"] in w["arc"] and w["recurring_cast"]
    assert w["notes"]["moods"] == {"negative": 1}
    from pipestory.narrator import facts

    a = facts.allowed_facts({k: w[k] for k in ("episodes", "screen_time", "best_focus", "biggest_comeback", "recurring_cast", "proud_moments", "notes", "episode_count")})
    assert facts.check_text("arc", w["arc"], a) == []  # the template obeys the same fact rules
    again = lb.summary(year_home, "week", "2026-W48")
    assert again["generated_at"] == w["generated_at"]  # cached until its episodes change
    m = lb.summary(year_home, "month", "2026-11")
    y = lb.summary(year_home, "year", "2025")
    assert m["label"] == "November 2026" and y["label"] == "Season 2025" and y["episode_count"] == 1
    with pytest.raises(ValueError):
        lb.period_dates("week", "2026-48")


def test_summary_from_a_local_storyteller_is_fact_checked(year_home, monkeypatch):
    toml = year_home / "pipestory.toml"
    text = toml.read_text(encoding="utf-8")
    toml.write_text(text.replace('provider = "fake"\nfake_mode = "echo"', 'provider = "ollama"'), encoding="utf-8")
    answers = iter([
        json.dumps({"title": "The Week the Tabs Lost", "arc": "Four episodes, one long focus and a rabbit hole you climbed out of."}),
        json.dumps({"title": "Seventeen Victories", "arc": "You won 17 battles this month, every single one of them before noon."}),
    ])

    class P:
        last_usage = {}

        def request_body(self, m, s):
            return {"messages": m}

        def complete(self, m, s):
            return next(answers)

    monkeypatch.setattr("pipestory.narrator.providers.make_provider", lambda s: P())
    try:
        w = lb.summary(year_home, "week", "2026-W48", force=True, log=lambda *x: None)
        assert w["title"] == "The Week the Tabs Lost" and w["writer"].startswith("ollama:")
        m = lb.summary(year_home, "month", "2026-11", force=True, log=lambda *x: None)
        assert m["writer"] == "template"  # "17" is not in the month: rejected
    finally:
        toml.write_text(text, encoding="utf-8")


def test_exports(year_home, tmp_path):
    out = tmp_path / "exports"
    pdf = lb.export(year_home, date(2026, 11, 24), date(2026, 11, 27), "pdf", out)
    data = open(pdf["path"], "rb").read()
    assert data[:5] == b"%PDF-" and pdf["pages"] >= 2 + 4
    md = lb.export(year_home, date(2026, 11, 24), date(2026, 11, 27), "md", out)
    with zipfile.ZipFile(md["path"]) as z:
        names = z.namelist()
        assert "index.md" in names and sum(n.endswith(".md") and n != "index.md" for n in names) == 4
        assert any(n.startswith("photos/2026-11-27/") for n in names)  # chosen screenshots come along
    js = lb.export(year_home, date(2026, 11, 24), date(2026, 11, 27), "json", out)
    with zipfile.ZipFile(js["path"]) as z:
        assert len([n for n in z.namelist() if n.startswith("episodes/")]) == 4
        notes = json.loads(z.read("notes/2026-11-26.json"))
        assert notes and notes[0]["mood"] == "negative"
    with pytest.raises(ValueError):
        lb.export(year_home, date(2020, 1, 1), date(2020, 1, 2), "pdf", out)


def test_cli(year_home, capsys):
    assert main(["star", "--date", "2026-11-24"]) == 0
    assert main(["lookback", "shelf"]) == 0
    assert any(s["date"] == "2026-11-24" for s in json.loads(capsys.readouterr().out.strip().splitlines()[-1])["shelf"])
    assert main(["lookback", "summary", "--month", "2026-11"]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["label"] == "November 2026"
    assert main(["lookback", "summary"]) == 2
    assert main(["lookback", "onthisday", "--date", "2026-11-27"]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["episodes"][0]["date"] == "2025-11-27"
    assert main(["export", "--from", "2026-11-24", "--to", "2026-11-25", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["episodes"] == 2
