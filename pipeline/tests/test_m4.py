"""M4: notes (format, processing, insights, ingest, retention), quiet days told
by a note, memory for the next episode, speech model download and transcription."""

import hashlib
import http.server
import json
import os
import shutil
import sys
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from pipestory import db, morning, notes, whisper
from pipestory.cli import main
from pipestory.config import Config, Paths
from pipestory.run import run
from pipestory.simulate import NOTE_SAD, chrome_dir, simulate

D = date(2026, 11, 27)
FIX = Path(__file__).parent / "fixtures"
ANDROID = "android-0123456789abcdef"  # the phone's id format: android-<16 hex> (24 chars)


@pytest.fixture
def sim_home(tmp_path, monkeypatch):
    h = tmp_path / "PipeStory"
    monkeypatch.setenv("PIPESTORY_HOME", str(h))
    return h


def phone_note(home: Path, d: date, kind: str = "text", text: str = "Lunch with the team took longer than planned, worth it.", hm="12:05:01"):
    stem = f"note-{d.strftime('%Y%m%d')}T{hm.replace(':', '')}Z-0be1c2d3"
    folder = home / "media" / d.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    n = {"v": 1, "note_id": f"{ANDROID}-{stem[5:]}", "device_id": ANDROID, "source": "android", "kind": kind,
         "recorded_utc": f"{d.isoformat()}T{hm}Z", "story_date": d.isoformat(), "language": "en"}
    if kind == "text":
        n["text"] = text
    else:
        (folder / f"{stem}.m4a").write_bytes(b"\x00\x00\x00\x18ftypM4A ")
        n |= {"audio": f"{stem}.m4a", "duration_sec": 42}
    (folder / f"{stem}.json.tmp").write_text(json.dumps(n), encoding="utf-8")
    os.replace(folder / f"{stem}.json.tmp", folder / f"{stem}.json")
    return n


# ------------------------------------------------------------- format --


def test_phone_notes_with_24_char_device_ids(sim_home):
    simulate(sim_home, "quiet-day", D, 1)
    t = phone_note(sim_home, D)
    v = phone_note(sim_home, D, "voice", hm="13:00:00")
    found = {n["note_id"]: n for n in notes.scan(sim_home, D)}
    assert found[t["note_id"]]["problems"] == [] and found[v["note_id"]]["problems"] == []
    assert len(ANDROID) == 24 and found[t["note_id"]]["device_id"] == ANDROID
    res = notes.process(sim_home, Config.load(sim_home), D, log=lambda *x: None)
    assert res["insights"] == 1 and res["needs_conversion"] == [v["note_id"]]  # m4a: the app converts it first
    assert run(sim_home, D, force=True, log=lambda *a: None, chrome_dir=chrome_dir(sim_home), ep_opts={"toast": False}) == 0
    con = db.connect(Paths(sim_home).db, read_only=True)
    try:
        rows = con.execute("SELECT note_id, device_id, source, kind FROM bronze_voice_notes ORDER BY kind").fetchall()
        ins = con.execute("SELECT note_id, mood FROM silver_voice_insights").fetchall()
    finally:
        con.close()
    assert [r[1:] for r in rows] == [(ANDROID, "android", "text"), (ANDROID, "android", "voice")]
    assert ins == [(t["note_id"], "positive")]


@pytest.mark.parametrize("bad,problem", [
    ({"kind": "audio"}, "kind must be voice or text"),
    ({"v": 2}, "v must be 1"),
    ({"story_date": "27-11-2026"}, "not a date"),
    ({"text": ""}, "text notes need text"),
    ({"text": "x" * 5001}, "longer than"),
])
def test_invalid_notes_are_reported_not_ingested(sim_home, bad, problem):
    n = phone_note(sim_home, D)
    p = next((sim_home / "media" / D.isoformat()).glob("note-*.json"))
    p.write_text(json.dumps(n | bad), encoding="utf-8")
    got = notes.scan(sim_home, D)[0]
    assert any(problem in x for x in got["problems"]), got["problems"]


def test_tmp_files_and_orphan_audio_are_ignored(sim_home):
    folder = sim_home / "media" / D.isoformat()
    folder.mkdir(parents=True)
    (folder / "note-20261127T010000Z-aaaaaaaa.json.tmp").write_text("{}", encoding="utf-8")
    (folder / "note-20261127T010000Z-aaaaaaaa.webm").write_bytes(b"x")
    assert notes.scan(sim_home, D) == []


def test_add_list_delete_desktop_notes(sim_home):
    simulate(sim_home, "quiet-day", D, 1)
    n = notes.add(sim_home, D, "text", text="  Proud of the demo today. Tomorrow I will write the docs.  ")
    assert n["source"] == "windows" and n["note_id"].startswith("win-sim0000000001-") and n["text"].startswith("Proud")
    stem = notes.new_stem()
    (sim_home / "media" / D.isoformat() / f"{stem}.webm").write_bytes(b"webm")
    v = notes.add(sim_home, D, "voice", audio=f"{stem}.webm", duration_sec=12, stem=stem)
    with pytest.raises(notes.NoteError):
        notes.add(sim_home, D, "voice", audio="note-x.webm", duration_sec=5, stem="note-x")
    with pytest.raises(notes.NoteError):
        notes.add(sim_home, D, "voice", audio=f"{stem}.webm", duration_sec=601, stem=stem)
    cfg = Config.load(sim_home)
    notes.process(sim_home, cfg, D, log=lambda *x: None)
    lst = {x["note_id"]: x for x in notes.listing(sim_home, cfg, D)}
    assert lst[n["note_id"]]["state"] == "ready" and lst[n["note_id"]]["mood"] == "positive"
    assert lst[n["note_id"]]["promises"] == ["Tomorrow I will write the docs."]
    assert lst[v["note_id"]]["state"] == "needs_conversion" and lst[v["note_id"]]["audio"] == f"{stem}.webm"
    assert notes.delete(sim_home, v["note_id"]) and not list((sim_home / "media" / D.isoformat()).glob(stem + "*"))
    assert not notes.delete(sim_home, "nope")


# ----------------------------------------------------------- insights --


@pytest.mark.parametrize("text,mood,promises,corrections", [
    (NOTE_SAD, "negative", 2, 1),
    ("Hari ini seru dan aku bangga. Besok saya akan presentasi.", "positive", 1, 0),
    ("Meeting all day. Nothing much.", "neutral", 0, 0),
    ("Great demo but I'm exhausted. The 95 minutes was actually lunch with the team.", "mixed", 0, 1),
])
def test_rule_insights(text, mood, promises, corrections):
    r = notes.rule_insights(text)
    assert (r["mood"], len(r["promises"]), len(r["corrections"])) == (mood, promises, corrections)


def test_insights_are_scrubbed_and_cloud_needs_approval(sim_home, monkeypatch):
    simulate(sim_home, "quiet-day", D, 1)
    toml = sim_home / "pipestory.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace('provider = "fake"', 'provider = "anthropic"\nallow_cloud = true'), encoding="utf-8")
    called = []
    monkeypatch.setattr("pipestory.narrator.providers.make_provider", lambda s: called.append(s) or None)
    notes.add(sim_home, D, "text", text="Mail budi@example.com, PIN is 4821. Tomorrow I will call 0812 5550 1234.")
    notes.process(sim_home, Config.load(sim_home), D, log=lambda *x: None)
    ins = notes.scan(sim_home, D)[0]["insights"]
    assert called == [] and ins["extractor"] == "rules"  # cloud not approved yet: nothing sent
    blob = json.dumps(ins)
    assert "budi@example.com" not in blob and "4821" not in blob and "5550" not in blob
    assert "[email]" in ins["text_scrubbed"]


def test_local_llm_insights_with_payload_log(sim_home, monkeypatch):
    simulate(sim_home, "quiet-day", D, 1)
    toml = sim_home / "pipestory.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace('provider = "fake"', 'provider = "ollama"'), encoding="utf-8")

    class P:
        last_usage = {}

        def request_body(self, messages, schema):
            return {"messages": messages}

        def complete(self, messages, schema):
            assert "budi@example.com" not in messages[-1]["content"]
            return json.dumps({"mood": "positive", "promises": ["write the docs"], "corrections": []})

    monkeypatch.setattr("pipestory.narrator.providers.make_provider", lambda s: P())
    notes.add(sim_home, D, "text", text="Good day, ping budi@example.com tomorrow.")
    notes.process(sim_home, Config.load(sim_home), D, log=lambda *x: None)
    ins = notes.scan(sim_home, D)[0]["insights"]
    assert ins["extractor"].startswith("ollama:") and ins["promises"] == ["write the docs"]
    assert list((sim_home / "logs" / "prompts" / "notes").glob("*-payload.json"))


# --------------------------------------------- episodes built with notes --


def test_quiet_day_with_only_a_note_gets_an_episode_around_it(sim_home):
    simulate(sim_home, "quiet-day", D, 1)
    (sim_home / "spool" / f"{D}.jsonl").unlink()  # nothing on screen at all
    notes.add(sim_home, D, "text", text="Spent the day at the beach with family. I'm so happy. Tomorrow I will plan the week.",
              recorded_utc=datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc))
    assert morning.has_data(Paths(sim_home), D)
    run(sim_home, D, force=True, log=lambda *a: None, chrome_dir=chrome_dir(sim_home), ep_opts={"toast": False})
    ep = json.loads((Paths(sim_home).episodes / f"{D}.json").read_text(encoding="utf-8"))
    assert ep["quiet_day"] and ep["validation_status"] == "passed"
    assert "19:00" in ep["hook"]  # the note's local time is the concrete moment
    assert "plan the week" in ep["next_time"]["body"]
    md = Path(ep["markdown_path"]).read_text(encoding="utf-8")
    assert "## Director's commentary" in md and "beach with family" in md


def test_next_episode_remembers_mood_promises_and_softens_roast(sim_home):
    simulate(sim_home, "noted-quiet-day", D, 1)
    run(sim_home, D, force=True, log=lambda *a: None, chrome_dir=chrome_dir(sim_home), ep_opts={"toast": False})
    d2 = D + timedelta(days=1)
    simulate(sim_home, "normal-workday", d2, 1)
    run(sim_home, d2, force=True, log=lambda *a: None, chrome_dir=chrome_dir(sim_home), ep_opts={"toast": False})
    from pipestory.narrator.engine import build_input

    con = db.connect(Paths(sim_home).db)
    try:
        inp = build_input(con, Config.load(sim_home), d2, "roast", 2)
        coach = build_input(con, Config.load(sim_home), d2, "coach", 2)
    finally:
        con.close()
    assert inp["soften"] is True and "soften" not in coach
    assert inp["recent_notes"][0]["mood"] == "negative"
    assert "Tomorrow I will finish the partition fix before lunch." in inp["recent_notes"][0]["promises"]
    assert inp["recent_notes"][0]["corrections"]
    ep = json.loads((Paths(sim_home).episodes / f"{d2}.json").read_text(encoding="utf-8"))
    assert "you promised" in ep["previously_on"].lower()


def test_note_texts_in_the_prompt_are_scrubbed(sim_home):
    from pipestory.simulate import PRIVACY_SECRETS, find_secrets

    simulate(sim_home, "privacy-trap", D, 1)
    run(sim_home, D, force=True, log=lambda *a: None, chrome_dir=chrome_dir(sim_home), ep_opts={"toast": False})
    logs = (sim_home / "logs" / "prompts" / D.isoformat()).glob("*-payload.json")
    payloads = {p.name: p.read_text(encoding="utf-8") for p in logs}
    payload = next(v for k, v in payloads.items() if "-mode-" not in k)  # the episode's (the moments' is checked below too)
    assert "notes_today" in payload and "rotate them" in payload  # the note reached the narrator ...
    assert find_secrets(payloads, PRIVACY_SECRETS) == []  # ... without any secret, in any request


def test_audio_retention_keeps_transcripts(sim_home):
    simulate(sim_home, "noted-quiet-day", D, 1)
    cfg = Config.load(sim_home)
    notes.process(sim_home, cfg, D, log=lambda *x: None)
    n = notes.scan(sim_home, D)[0]
    p = sim_home / "media" / D.isoformat() / f"{n['stem']}.json"
    p.write_text(json.dumps(json.loads(p.read_text(encoding="utf-8")) | {"recorded_utc": "2026-10-01T10:00:00Z"}), encoding="utf-8")
    r = notes.retention(cfg, sim_home, D)
    assert r.rows_in == 1
    n = notes.scan(sim_home, D)[0]
    assert not n["audio_exists"] and n["transcript"]["text"] and n["insights"]
    assert notes.listing(sim_home, cfg, D)[0]["state"] == "ready"


def test_cli_notes(sim_home, capsys, monkeypatch):
    import io

    simulate(sim_home, "quiet-day", D, 1)
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO("Catatan: hari ini capek tapi puas.".encode())))
    assert main(["notes", "add", "--date", "2026-11-27", "--kind", "text", "--json"]) == 0
    nid = json.loads(capsys.readouterr().out.strip().splitlines()[-1])["note_id"]
    assert main(["notes", "process", "--date", "2026-11-27", "--json"]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert json.loads(out[-1])["insights"] == 1
    assert main(["notes", "list", "--date", "2026-11-27", "--json"]) == 0
    lst = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert lst["notes"][0]["mood"] == "mixed" and lst["notes"][0]["time"]
    assert main(["notes", "delete", "--id", nid]) == 0
    assert main(["voice", "status"]) == 0
    st = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert st["ready"] is False and st["model"] == "small" and st["download_mb"] > 400


# -------------------------------------------------------------- speech --


class _Files(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def test_download_verifies_the_checksum(tmp_path):
    (tmp_path / "srv").mkdir()
    (tmp_path / "srv" / "m.bin").write_bytes(b"model-bytes" * 1000)
    good = hashlib.sha256(b"model-bytes" * 1000).hexdigest()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), lambda *a, **k: _Files(*a, directory=str(tmp_path / "srv"), **k))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/m.bin"
    try:
        seen = []
        whisper.download(url, tmp_path / "out" / "m.bin", good, 11000, "test model", seen.append)
        assert (tmp_path / "out" / "m.bin").exists() and seen[-1]["pct"] == 100
        with pytest.raises(whisper.WhisperError, match="damaged"):
            whisper.download(url, tmp_path / "out" / "bad.bin", "0" * 64, 11000, "test model", lambda e: None)
        assert not (tmp_path / "out" / "bad.bin").exists() and not (tmp_path / "out" / "bad.bin.part").exists()
    finally:
        srv.shutdown()


def test_needs_model_until_downloaded(sim_home):
    simulate(sim_home, "noted-quiet-day", D, 1)
    toml = sim_home / "pipestory.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace('engine = "fake"', 'engine = "whisper.cpp"'), encoding="utf-8")
    res = notes.process(sim_home, Config.load(sim_home), D, log=lambda *x: None)
    assert res["needs_model"] and res["transcribed"] == 0


@pytest.mark.skipif(not os.environ.get("PIPESTORY_WHISPER_TEST"), reason="downloads whisper.cpp and the tiny model (CI windows job)")
def test_real_transcription_of_speech(sim_home, monkeypatch):
    cache = os.environ.get("PIPESTORY_WHISPER_CACHE")  # CI: tools/ci/fetch_whisper.py filled it (cache, mirror, upstream)
    if cache:
        base = Path(cache).resolve().as_uri()
        b = whisper.BINARIES[whisper.platform_key()]
        monkeypatch.setitem(b, "url", f"{base}/{Path(b['url']).name}")
        monkeypatch.setattr(whisper, "MODEL_URL", base + "/ggml-{name}.bin")
    st = whisper.setup(sim_home, "tiny")
    assert st["ready"] and whisper.exe_path(sim_home).exists()
    t = whisper.transcribe(sim_home, FIX / "audio" / "jfk.wav", "tiny")
    assert "country" in t.text.lower() and t.language == "en" and t.engine == "whisper.cpp"
    # the whole note path: a voice note with a 16 kHz WAV beside it
    simulate(sim_home, "quiet-day", D, 1)
    toml = sim_home / "pipestory.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace('engine = "fake"', 'engine = "whisper.cpp"\nwhisper_model = "tiny"'), encoding="utf-8")
    stem = notes.new_stem()
    folder = sim_home / "media" / D.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIX / "audio" / "jfk.wav", folder / f"{stem}.webm")  # stand-in for the recording
    shutil.copy(FIX / "audio" / "jfk.wav", folder / f"{stem}.16k.wav")
    notes.add(sim_home, D, "voice", audio=f"{stem}.webm", duration_sec=11, stem=stem)
    res = notes.process(sim_home, Config.load(sim_home), D, log=print)
    assert res["transcribed"] == 1, res
    n = notes.scan(sim_home, D)[0]
    assert "country" in n["transcript"]["text"].lower() and not (folder / f"{stem}.16k.wav").exists()
    assert "country" in n["insights"]["text_scrubbed"].lower()


def test_notes_exactly_as_the_phone_sync_service_writes_them(sim_home):
    """app/src-tauri/src/sync/api.rs (Android companion): 16-hex stems, android-<16 hex>
    device ids, text notes with duration/audio null, voice notes as m4a."""
    simulate(sim_home, "quiet-day", D, 1)
    dev = "android-3f9c2a1e7b04d5c6"
    folder = sim_home / "media" / D.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    text_stem = "note-20261127T120501Z-0be1c2d3a4b5c6d7"
    (folder / f"{text_stem}.json").write_text(json.dumps({
        "v": 1, "note_id": f"{dev}-{text_stem[5:]}", "device_id": dev, "source": "android", "kind": "text",
        "recorded_utc": "2026-11-27T12:05:01Z", "story_date": D.isoformat(), "duration_sec": None, "audio": None,
        "text": "Lunch with the team took longer, worth it.\nTomorrow I will fix the flaky test.", "language": "en"}), encoding="utf-8")
    voice_stem = "note-20261127T130000Z-ffee0011aabbccdd"
    (folder / f"{voice_stem}.m4a").write_bytes(b"\x00\x00\x00\x18ftypM4A ")
    (folder / f"{voice_stem}.json").write_text(json.dumps({
        "v": 1, "note_id": f"{dev}-{voice_stem[5:]}", "device_id": dev, "source": "android", "kind": "voice",
        "recorded_utc": "2026-11-27T13:00:00.250Z", "story_date": D.isoformat(), "duration_sec": 42, "audio": f"{voice_stem}.m4a",
        "text": None, "language": None}), encoding="utf-8")
    found = notes.scan(sim_home, D)
    assert [n["problems"] for n in found] == [[], []]
    res = notes.process(sim_home, Config.load(sim_home), D, log=lambda *x: None)
    assert res["insights"] == 1 and res["needs_conversion"] == [f"{dev}-{voice_stem[5:]}"]
    lst = {n["kind"]: n for n in notes.listing(sim_home, Config.load(sim_home), D)}
    assert lst["text"]["source"] == "android" and lst["text"]["promises"] == ["Tomorrow I will fix the flaky test."]
    assert lst["voice"]["state"] == "needs_conversion" and lst["voice"]["audio"] == f"{voice_stem}.m4a"
    assert run(sim_home, D, force=True, log=lambda *a: None, chrome_dir=chrome_dir(sim_home), ep_opts={"toast": False}) == 0
    con = db.connect(Paths(sim_home).db, read_only=True)
    try:
        assert con.execute("SELECT count(*) FROM bronze_voice_notes WHERE source = 'android' AND device_id = ?", [dev]).fetchone()[0] == 2
    finally:
        con.close()


def test_notes_list_days(sim_home, capsys, monkeypatch):
    """0.9 Notes page: `notes list --days N` returns the notes of the last N story days."""
    from pipestory.cli import main  # noqa: PLC0415

    simulate(sim_home, "quiet-day", D, 1)
    notes.add(sim_home, D, "text", text="A note for the Notes page.")
    monkeypatch.setenv("PIPESTORY_HOME", str(sim_home))
    capsys.readouterr()
    assert main(["notes", "list", "--date", D.isoformat(), "--days", "3", "--json"]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["days"] == 3 and [n["kind"] for n in out["notes"]] == ["text"]  # text appears once processed
