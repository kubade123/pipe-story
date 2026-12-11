"""Fixes from the desktop review: search on real episodes, the CLI the app calls on a
simulated week, quotes checked against the person's words, duration words, photo days,
export range."""

import json
from datetime import date, timedelta

import pytest

from pipestory import db, myphotos, search
from pipestory.cli import main
from pipestory.config import Config, Paths
from pipestory.narrator import facts
from pipestory.narrator.facts import check_episode, extract
from pipestory.run import run
from pipestory.simulate import chrome_dir, simulate

D = date(2026, 11, 23)
DAYS = [D + timedelta(days=i) for i in range(5)]


@pytest.fixture(scope="module")
def week(tmp_path_factory):
    """A simulated work week built by the real pipeline (not hand-written JSON)."""
    home = tmp_path_factory.mktemp("week") / "PipeStory"
    mp = pytest.MonkeyPatch()
    mp.setenv("PIPESTORY_HOME", str(home))
    try:
        for d in DAYS:
            simulate(home, "normal-workday", d, 1)
            assert run(home, d, force=True, log=lambda *a: None, chrome_dir=chrome_dir(home), ep_opts={"toast": False}) == 0
        yield home
    finally:
        mp.undo()


def cli(capsys, *args):
    capsys.readouterr()
    code = main(list(args))
    out = capsys.readouterr().out.strip()
    last = out.splitlines()[-1] if out else ""
    return code, (json.loads(last) if last.startswith("{") else out)


def test_real_episodes_have_next_time_dict(week):
    ep = json.loads((Paths(week).episodes / f"{DAYS[0]}.json").read_text(encoding="utf-8"))
    assert isinstance(ep["next_time"], dict)


def test_search_finds_words_of_real_episodes(week):
    ep = json.loads((Paths(week).episodes / f"{DAYS[1]}.json").read_text(encoding="utf-8"))
    word = max((w for w in ep["acts"][0]["paragraphs"][0].split() if w.isalpha()), key=len)
    r = search.search(week, word)
    assert any(x["date"] == DAYS[1].isoformat() for x in r["results"]), (word, r)
    nt = ep["next_time"].get("heading") or ep["next_time"].get("body")
    assert nt and search.search(week, nt.split()[0])["results"]


def test_cli_the_app_calls_on_a_week(week, capsys):
    code, out = cli(capsys, "search", "model")
    assert code == 0 and "results" in out
    for args in (("onthisday", "--date", DAYS[0].isoformat()), ("agotoday", "--date", DAYS[-1].isoformat()), ("periods",), ("shelf",), ("summary", "--week", "2026-W48")):
        code, out = cli(capsys, "lookback", *args)
        assert code == 0, (args, out)
    code, out = cli(capsys, "storage", "info")
    assert code == 0 and isinstance(out, dict)
    outdir = week / "exports-test"
    code, out = cli(capsys, "export", "--from", DAYS[0].isoformat(), "--to", DAYS[-1].isoformat(), "--format", "md", "--out", str(outdir))
    assert code == 0 and list(outdir.iterdir())


def test_export_reversed_range_is_a_clear_error(week, capsys):
    capsys.readouterr()
    code = main(["export", "--from", DAYS[-1].isoformat(), "--to", DAYS[0].isoformat(), "--format", "md"])
    cap = capsys.readouterr()
    assert code != 0 and "is after" in cap.out + cap.err


def test_export_reversed_range_message(week):
    from pipestory import lookback

    with pytest.raises(ValueError, match="is after"):
        lookback.export(week, DAYS[-1], DAYS[0], "md")


# --- quotes (B7, B8) -------------------------------------------------------------------

INP = {
    "language": "en", "beats": [], "cast": [],
    "notes_today": [{"time": "10:00", "kind": "voice", "text": "I want to finish the parser before lunch, part of me wants to quit"}],
    "beats_photos": [],
}
INP["beats"] = [{"beat_id": "b1", "start": "10:00", "end": "11:00", "owner_photos": [{"caption": "my messy desk at noon"}]}]


def ep_with(text, hook="At 10:00 you started."):
    return {"hook": hook, "acts": [{"beat_id": "b1", "heading": "Act", "paragraphs": [text]}], "cast": []}


def quote_errs(text, **kw):
    return [e for e in check_episode(ep_with(text, **kw), INP) if "quote" in e]


def test_invented_quote_in_act_fails():
    assert quote_errs('You said "I quit this job today" and meant it.')


def test_real_quote_from_note_transcript_and_caption_passes():
    assert not quote_errs('You said "finish the parser before lunch" out loud.')
    assert not quote_errs('The desk looked like "my messy desk at noon" says.')
    assert not quote_errs("You said “part of me wants to quit” softly.")


def test_invented_quote_in_hook_fails():
    assert quote_errs("Fine.", hook='At 10:00 you said "I hate everything here".')


def test_one_word_quote_and_song_title_are_not_speech():
    assert not quote_errs('A "productive" hour.')
    assert not quote_errs('You played "Some Long Song" by Someone.')


def test_quote_matches_whole_words_and_needs_two_words():
    inp = {**INP, "notes_today": [{"time": "10:00", "kind": "text", "text": "part of the plan"}]}
    ok = {"hook": "", "acts": [], "cast": [], "in_your_words": [{"quote": "art", "source": "note"}], "lenses": []}
    assert any("at least 2 words" in e for e in facts.lens_errors(ok, inp))
    ok["in_your_words"] = [{"quote": "art of", "source": "note"}]
    assert any("not word for word" in e for e in facts.lens_errors(ok, inp))
    ok["in_your_words"] = [{"quote": "part of the", "source": "note"}]
    assert not any("in_your_words" in e for e in facts.lens_errors(ok, inp))


# --- durations (B9, B10) ----------------------------------------------------------------

def test_ones_and_tens_are_not_seconds():
    for t in ("the way real ones usually do", "tens of tabs", "one s"):
        assert extract(t)[1] == [], t
    assert extract("it took 5s")[1] and extract("it took 5 s")[1] and extract("five seconds")[1]


def _ok(text, minutes, lang="en"):
    from pipestory.narrator.facts import Allowed, check_text

    return check_text("x", text, Allowed(minutes={float(minutes)}, lang=lang)) == []


def test_almost_is_below_and_over_is_above():
    assert _ok("almost 2 hours", 115) and not _ok("almost 2 hours", 125)
    assert _ok("over 2 hours", 125) and not _ok("over 2 hours", 115)
    assert _ok("nearly 30 min", 29) and not _ok("nearly 30 min", 31)
    assert _ok("bertahan hampir setengah jam", 28, "id") and not _ok("bertahan hampir setengah jam", 33, "id")
    assert _ok("lebih dari 2 jam", 125, "id") and not _ok("lebih dari 2 jam", 115, "id")
    assert _ok("hampir 2 jam", 118, "id") and not _ok("hampir 2 jam", 122, "id")
    assert _ok("2 hours", 125)  # no lean: unchanged


# --- own photo on another day (B12) ------------------------------------------------------

def test_photo_from_another_day_is_not_placed_by_clock(tmp_path, monkeypatch):
    monkeypatch.setenv("PIPESTORY_HOME", str(tmp_path))
    home = tmp_path
    day = date(2026, 11, 21)
    (Paths(home).episodes).mkdir(parents=True)
    (Paths(home).episodes / f"{day}.json").write_text(json.dumps({"acts": [{"beat_id": "b1"}, {"beat_id": "b2"}], "beats": [
        {"beat_id": "b1", "start": "09:00", "end": "10:00"}, {"beat_id": "b2", "start": "18:00", "end": "19:00"}]}), encoding="utf-8")
    folder = myphotos.folder(home, day)
    folder.mkdir(parents=True)
    (folder / "mine.json").write_text(json.dumps({"photos": [
        {"photo_id": "mine-0000000000aa", "file": "mine-0000000000aa.jpg", "taken_local": "2026-11-18T18:06"},
        {"photo_id": "mine-0000000000bb", "file": "mine-0000000000bb.jpg", "taken_local": "2026-11-21T18:06"},
        {"photo_id": "mine-0000000000cc", "file": "mine-0000000000cc.jpg", "taken_local": "2026-11-22T02:30"},  # 02:30 is still the story day (day starts 04:00)
    ]}), encoding="utf-8")
    cfg = Config.load(home)
    by = {p["photo_id"]: p for p in myphotos.placed(home, cfg, day)}
    assert by["mine-0000000000aa"]["beat_id"] is None
    assert by["mine-0000000000bb"]["beat_id"] == "b2" and by["mine-0000000000bb"]["placed_by"] == "time"
    assert by["mine-0000000000cc"]["beat_id"] is not None
