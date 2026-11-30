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
    assert s["aggregate"]["runs"] == 14 and s["aggregate"]["pass_rate"] == 1.0  # 7 tracks x 2 days
    assert s["tracks"] == ["en:roast", "en:coach", "en:noir", "id:roast", "id:coach", "id:noir", "id:mbak-senja"]
    assert all(lc["rate"] == 1.0 and lc["doc_language_ok"] for lc in s["language_check"].values()), s["language_check"]
    assert s["per_language"]["id"]["runs"] == 8 and s["per_language"]["id"]["pass_rate"] == 1.0
    soul_runs = [r for r in s["runs"] if r["voice"] == "id:mbak-senja"]
    assert soul_runs and all((r["soul"] or {}).get("name") == "Mbak Senja" for r in soul_runs)
    assert s["privacy"]["leaks"] == 0 and s["privacy"]["secrets_seeded"] >= 10 and s["privacy"]["prompt_files_scanned"] >= 6
    assert s["title_diversity"]["identical_pairs"] == 6  # the fake narrator ignores the voice
    html = (run / "report.html").read_text(encoding="utf-8")
    assert "<!doctype html>" in html and "Privacy check" in html and "src=" not in html  # self-contained
    assert "Language" in html and "id:mbak-senja" in html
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
    rc = story_eval.main(["--provider", "fake", "--scenarios", "quiet-day,late-night", "--voices", "roast,coach,noir", "--max-calls", "4", "--out", str(tmp_path)])
    assert rc == 0
    (run,) = list(tmp_path.iterdir())
    s = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    assert s["guard"]["calls"] == 4 and "max-calls 4" in s["guard"]["stopped"]
    st = {(r["scenario"], r["voice"]): r["status"] for r in s["runs"]}
    assert len(st) == 6 and sum(x == "passed" for x in st.values()) == 4
    # voices run in order, each over consecutive days: noir is the one the guard stopped
    assert {st[("quiet-day", "en:noir")], st[("late-night", "en:noir")]} <= {"guard-stopped", "skipped"}


def test_language_detection():
    assert story_eval.detect_language("Pukul 10:31 kamu membuka tab yang nggak perlu, dan itu sudah biasa.")["lang"] == "id"
    assert story_eval.detect_language("At 10:31 you opened the tab that you did not need, and that was it.")["lang"] == "en"
    assert story_eval.detect_language("")["lang"] is None
    assert story_eval.parse_tracks("en:roast,id:mbak-senja") == [("en", "roast"), ("id", "mbak-senja")]
    with pytest.raises(SystemExit):
        story_eval.parse_tracks("id:nobody")


def test_title_similarity():
    same = story_eval.title_similarity(["The Tab That Ate the Morning"] * 3)
    assert same["jaccard"] == 1.0 and same["identical_pairs"] == 3
    diff = story_eval.title_similarity(["Ctrl+Tab Olympics", "Close the loop on report.sql", "The Case of the Missing Morning"])
    assert diff["jaccard"] < 0.2 and diff["identical_pairs"] == 0


# --live must never pass without a live call (it used to report PASS with 0 calls)


def test_live_fails_without_the_anthropic_package(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "anthropic", None)  # import anthropic -> ImportError
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    with pytest.raises(SystemExit, match="anthropic package is not installed"):
        story_eval.main(["--scenarios", "quiet-day", "--out", str(tmp_path)])
    assert not list(tmp_path.iterdir()), "nothing ran"


def test_live_fails_without_a_readable_key(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "anthropic", type(sys)("anthropic"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="LIVE EVALUATION NOT POSSIBLE: .*cannot be read"):
        story_eval.main(["--scenarios", "quiet-day", "--key-file", str(tmp_path / "missing.env"), "--out", str(tmp_path)])
    empty = tmp_path / "empty.env"
    empty.write_text("OTHER=1\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="no ANTHROPIC_API_KEY= line"):
        story_eval.main(["--scenarios", "quiet-day", "--key-file", str(empty), "--out", str(tmp_path)])


def test_live_fails_when_no_call_succeeds(monkeypatch, tmp_path, capsys):
    monkeypatch.setitem(sys.modules, "anthropic", type(sys)("anthropic"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")

    def unreachable(self, messages, schema):
        raise prov.ProviderError("anthropic: not reachable (test)")

    monkeypatch.setattr(prov.AnthropicProvider, "complete", unreachable)
    rc = story_eval.main(["--scenarios", "quiet-day", "--voices", "roast", "--out", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 1 and "LIVE EVALUATION FAILED: 0 live calls were made" in out
