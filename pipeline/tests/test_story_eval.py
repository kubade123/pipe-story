"""tools/story-eval with the fake provider (no network): report, privacy check,
title diversity and the cost guard."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import story_eval  # noqa: E402

from pipestory.narrator import providers as prov  # noqa: E402


@pytest.fixture(autouse=True)
def restore(monkeypatch):
    monkeypatch.setattr(prov.AnthropicProvider, "complete", prov.AnthropicProvider.complete)
    monkeypatch.setattr(prov.FakeProvider, "complete", prov.FakeProvider.complete)
    monkeypatch.delenv("PIPESTORY_HOME", raising=False)
    monkeypatch.delenv("PIPESTORY_CHROME_USER_DATA", raising=False)


def test_fake_eval_writes_report(tmp_path, capsys):
    assert story_eval.main(["--provider", "fake", "--scenarios", "quiet-day,privacy-trap", "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    (run,) = list(tmp_path.iterdir())
    s = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    assert s["aggregate"]["runs"] == 6 and s["aggregate"]["pass_rate"] == 1.0
    assert s["privacy"]["leaks"] == 0 and s["privacy"]["secrets_seeded"] >= 10 and s["privacy"]["prompt_files_scanned"] >= 6
    assert s["title_diversity"]["identical_pairs"] == 6  # the fake narrator ignores the voice
    html = (run / "report.html").read_text(encoding="utf-8")
    assert "<!doctype html>" in html and "Privacy check" in html and "src=" not in html  # self-contained
    assert "report:" in out


def test_cost_guard_stops_before_the_limit():
    g = story_eval.CostGuard(max_calls=30, max_usd=0.013, price_in=0.10e-6, price_out=0.50e-6)
    assert round(g.worst_case(5000, 16000), 4) == 0.0085  # input + the full max_tokens of output
    for _ in range(2):
        g.before(5000, 16000)
        g.after({"input_tokens": 5000, "output_tokens": 4000})
    assert round(g.spent, 4) == 0.005
    with pytest.raises(story_eval.GuardStop):
        g.before(5000, 16000)  # 0.005 + 0.0085 could exceed 0.013: refused before the call
    assert "max-usd" in g.stopped and g.calls == 2
    with pytest.raises(story_eval.GuardStop):
        g.before(1, 1)  # stays stopped


def test_cost_guard_max_calls(tmp_path):
    rc = story_eval.main(["--provider", "fake", "--scenarios", "quiet-day,late-night", "--max-calls", "4", "--out", str(tmp_path)])
    assert rc == 0
    (run,) = list(tmp_path.iterdir())
    s = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    assert s["guard"]["calls"] == 4 and "max-calls 4" in s["guard"]["stopped"]
    st = {(r["scenario"], r["voice"]): r["status"] for r in s["runs"]}
    assert len(st) == 6 and sum(x == "passed" for x in st.values()) == 4
    # voices run in order, each over consecutive days: noir is the one the guard stopped
    assert {st[("quiet-day", "noir")], st[("late-night", "noir")]} <= {"guard-stopped", "skipped"}


def test_title_similarity():
    same = story_eval.title_similarity(["The Tab That Ate the Morning"] * 3)
    assert same["jaccard"] == 1.0 and same["identical_pairs"] == 3
    diff = story_eval.title_similarity(["Ctrl+Tab Olympics", "Close the loop on report.sql", "The Case of the Missing Morning"])
    assert diff["jaccard"] < 0.2 and diff["identical_pairs"] == 0
