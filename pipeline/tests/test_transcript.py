"""Word timing, paragraphs and the synced-transcript view of a voice note."""

import json
from pathlib import Path

from pipestory import notes
from pipestory.transcript import fake_words, index_at, paragraphs, text_of, view, words_from_tokens


def tok(text, a, b):
    return {"text": text, "offsets": {"from": int(a * 1000), "to": int(b * 1000)}}


def test_tokens_become_words_and_specials_are_dropped():
    toks = [tok("[_BEG_]", 0, 0), tok(" Hel", 0.1, 0.3), tok("lo", 0.3, 0.5), tok(",", 0.5, 0.52), tok(" world", 0.6, 1.0), tok("[_TT_50]", 1, 1)]
    ws = words_from_tokens(toks)
    assert [w["w"] for w in ws] == ["Hello,", "world"]
    assert ws[0] == {"w": "Hello,", "start": 0.1, "end": 0.52} or ws[0]["end"] <= ws[1]["start"]
    assert ws[0]["start"] == 0.1 and ws[1]["start"] == 0.6


def test_indonesian_and_unicode_words():
    ws = words_from_tokens([tok(" Aku", 0, .3), tok(" capek", .3, .8), tok(" banget", .8, 1.2), tok(" 😴", 1.2, 1.5)])
    assert text_of(ws) == "Aku capek banget 😴"


def test_times_never_go_backwards():
    ws = words_from_tokens([tok(" a", 1, 2), tok(" b", 0.5, 0.9), tok(" c", 3, 2)])
    assert [w["start"] for w in ws] == sorted(w["start"] for w in ws)
    assert all(w["end"] >= w["start"] for w in ws)


def _speech(sentences, gap):
    words, t = [], 0.0
    for s in sentences:
        for w in s.split():
            words.append({"w": w, "start": t, "end": t + 0.3})
            t += 0.35
        t += gap
    return words


def test_paragraphs_break_on_pauses_after_sentences():
    ws = _speech(["One two three four five six.", "Seven eight nine ten eleven twelve."], 1.0)
    ps = paragraphs(ws)
    assert [(p["first"], p["last"]) for p in ps] == [(0, 5), (6, 11)]
    assert ps[1]["start"] == ws[6]["start"] and ps[1]["end"] == ws[11]["end"]


def test_no_break_without_a_pause_and_short_bits_are_kept_together():
    ws = _speech(["One two three four five six.", "Seven eight nine ten eleven twelve."], 0.1)
    assert len(paragraphs(ws)) == 1
    ws = _speech(["Okay.", "Then we went on and it was fine."], 1.0)
    assert len(paragraphs(ws)) == 1


def test_hard_pause_breaks_mid_sentence_and_long_runs_break_at_sentence_end():
    ws = _speech(["a b c d e f g"], 0) + [{"w": "x", "start": 10, "end": 10.3}]
    assert len(paragraphs(ws)) == 2
    long = _speech(["word " * 39 + "end."] * 3, 0.1)
    assert len(paragraphs(long)) >= 2
    assert paragraphs([]) == []


def test_index_at_binary_search():
    ws = fake_words("a b c d")  # starts 0, .4, .8, 1.2
    assert index_at(ws, -1) == -1 and index_at(ws, 0) == 0 and index_at(ws, 0.39) == 0
    assert index_at(ws, 0.4) == 1 and index_at(ws, 99) == 3 and index_at([], 1) == -1


def test_view_without_words_is_plain():
    assert view({"text": "hi"})["paragraphs"] == [] and view(None)["words"] == []


def _voice(home: Path, with_words: bool):
    d = home / "media" / "2026-11-27"
    d.mkdir(parents=True)
    stem = "note-20261127T120000Z-0be1c2d3"
    n = {"v": 1, "note_id": f"d-{stem[5:]}", "device_id": "d", "source": "windows", "kind": "voice", "recorded_utc": "2026-11-27T12:00:00Z",
         "story_date": "2026-11-27", "audio": f"{stem}.wav", "duration_sec": 3}
    (d / f"{stem}.json").write_text(json.dumps(n))
    (d / f"{stem}.wav").write_bytes(b"RIFF")
    (d / f"{stem}.fake-transcript.txt").write_text("new words here", encoding="utf-8")
    t = {"text": "old text", "language": "en", "model": "x", "engine": "fake"}
    if with_words:
        t["words"] = fake_words("old text")
    (d / f"{stem}.transcript.json").write_text(json.dumps(t))
    return n, d, stem


def test_transcript_view_and_retime_keeps_text(tmp_path):
    n, d, stem = _voice(tmp_path, False)
    assert notes.transcript_view(tmp_path, n["note_id"])["words"] == []
    from pipestory.config import Config

    cfg = Config.load(tmp_path)
    cfg.voice = {"engine": "fake"}
    (d / f"{stem}.16k.wav").write_bytes(b"RIFF")
    res = notes.process(tmp_path, cfg, retime=n["note_id"], log=lambda *a: None)
    assert res["retimed"] == 1 and res["transcribed"] == 0
    v = notes.transcript_view(tmp_path, n["note_id"])
    assert v["text"] == "old text" and [w["w"] for w in v["words"]] == ["new", "words", "here"]
    assert len(v["paragraphs"]) == 1
    assert not (d / f"{stem}.16k.wav").exists()
