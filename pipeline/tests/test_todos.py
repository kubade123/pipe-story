"""To-dos from notes: extraction rules (Indonesian + English), the model's quotes, dedupe,
evidence suggestions, phone ticks (latest timestamp wins)."""

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from pipestory import db, todos
from pipestory.config import Config

D = date(2026, 11, 27)
NEXT = "2026-11-28"


def texts(items):
    return [i["text"] for i in items]


# ------------------------------------------------------------ rules --


@pytest.mark.parametrize("note,want", [
    ("Besok gua harus kirim invoice ke klien.", "Besok gua harus kirim invoice ke klien"),
    ("Jangan lupa bayar listrik.", "Jangan lupa bayar listrik"),
    ("Gua mau ngerapihin repo pipe-story minggu ini.", "Gua mau ngerapihin repo pipe-story minggu ini"),
    ("Capek banget hari ini. Besok gue harus bangun pagi buat meeting.", "Besok gue harus bangun pagi buat meeting"),
    ("I need to send the report to Dana.", "I need to send the report to Dana"),
    ("Tomorrow I'll call the bank about the card.", "Tomorrow I'll call the bank about the card"),
    ("Don't forget to renew the domain.", "Don't forget to renew the domain"),
])
def test_rules_find_intent(note, want):
    got = todos.extract_rules(note, D)
    assert texts(got) == [want]
    assert got[0]["due_day"] == NEXT
    # every quote is word for word in the note
    assert todos._plain(got[0]["quote"]) in todos._plain(note)


@pytest.mark.parametrize("note", [
    "Kemarin gua udah kirim invoice ke klien.",
    "Tadi gua harus ngejar deadline, udah beres.",
    "Udah selesai semua, gua mau tidur.",
    "Yesterday I needed to send the report, and I did.",
    "I already finished the slides, I will rest now.",
    "Apa gua harus kirim invoice besok?",
    "Hari ini lumayan, rapatnya panjang.",
])
def test_rules_skip_past_and_questions(note):
    assert todos.extract_rules(note, D) == []


def test_rules_due_days():
    assert todos.extract_rules("Lusa gua harus ke bank.", D)[0]["due_day"] == "2026-11-29"
    assert todos.extract_rules("I need to call mom.", D)[0]["due_day"] == NEXT  # default: next story day


def test_rules_two_in_one_note_and_no_repeat():
    got = todos.extract_rules("Besok gua harus kirim invoice. Besok gua harus kirim invoice. Jangan lupa bawa charger.", D)
    assert len(got) == 2


# -------------------------------------------------------- model quotes --


def test_llm_quote_must_be_word_for_word():
    note = "Besok gua harus kirim invoice ke klien, terus jangan lupa bayar listrik."
    raw = {"todos": [
        {"text": "Kirim invoice", "quote": "gua harus kirim invoice ke klien", "due": "tomorrow"},
        {"text": "Bayar pajak", "quote": "bayar pajak mobil", "due": "none"},  # never said
        {"text": "Bayar listrik", "quote": "Jangan lupa, bayar listrik!", "due": "none"},  # punctuation/case differ: still word for word
    ]}
    got = todos.valid_llm_todos(raw, note, D)
    assert texts(got) == ["Kirim invoice", "Bayar listrik"]
    assert got[0]["due_day"] == NEXT


# ------------------------------------------------------ store / dedupe --


@pytest.fixture
def con(tmp_path):
    c = db.connect(tmp_path / "t.duckdb")
    yield c
    c.close()


def note_row(con, note_id, day, text, hm="12:00:00"):
    con.execute("INSERT INTO silver_voice_insights VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                [note_id, day, f"{day}T{hm}", "text", text, "id", "neutral", "[]", "[]", "rules", None])


def cfg_of(home: Path) -> Config:
    (home).mkdir(parents=True, exist_ok=True)
    (home / "pipestory.toml").write_text('[llm]\nprovider = "none"\n', encoding="utf-8")
    return Config.load(home)


def test_build_extracts_once_and_never_duplicates(tmp_path, con):
    home = tmp_path / "home"
    cfg = cfg_of(home)
    note_row(con, "n1", "2026-11-27", "Besok gua harus kirim invoice. Capek sih.")
    r = todos.build(con, cfg, home, D, log=lambda *a: None)
    assert "1 new" in r.message
    for _ in range(3):  # rebuilds (also --force)
        todos.build(con, cfg, home, D, log=lambda *a: None)
    items = todos.listing(home)
    assert len(items) == 1 and items[0]["due_day"] == NEXT and items[0]["status"] == "open" and items[0]["note_id"] == "n1"
    assert con.execute("SELECT count(*) FROM silver_todos").fetchone()[0] == 1
    # same id even if the file is lost and rebuilt
    tid = items[0]["id"]
    (home / "todos.json").unlink()
    todos.build(con, cfg, home, D, log=lambda *a: None)
    assert [i["id"] for i in todos.listing(home)] == [tid]
    # a deleted to-do does not come back
    todos.set_status(home, tid, "dropped")
    todos.build(con, cfg, home, D, log=lambda *a: None)
    assert todos.listing(home) == []


def test_manual_edit_done_by(tmp_path):
    home = tmp_path / "home"
    t = todos.add(home, "Beli kabel HDMI", D)
    assert t["due_day"] == NEXT and t["source"] == "manual"
    assert todos.edit(home, t["id"], text="Beli kabel HDMI 2m")["text"] == "Beli kabel HDMI 2m"
    assert todos.set_status(home, t["id"], "done")["done_by"] == "you"
    assert todos.set_status(home, t["id"], "open")["done_by"] is None
    with pytest.raises(ValueError):
        todos.set_status(home, t["id"], "later")
    assert todos.set_status(home, "td-nope", "done") is None


# ------------------------------------------------------------ evidence --


def test_suggest_from_later_note(tmp_path, con):
    home = tmp_path / "home"
    cfg = cfg_of(home)
    note_row(con, "n1", "2026-11-26", "Besok gua harus kirim invoice ke klien.")
    note_row(con, "n2", "2026-11-27", "Udah kirim invoice ke klien, aman.", "18:00:00")
    note_row(con, "n3", "2026-11-27", "Udah beres nonton film.", "19:00:00")
    todos.build(con, cfg, home, D, log=lambda *a: None)
    [t] = todos.listing(home)
    assert t["status"] == "open" and t["suggested"]["kind"] == "note"  # only a suggestion
    assert todos.set_status(home, t["id"], "done")["done_by"] == "suggested"


def test_suggest_from_activity_and_threshold(tmp_path, con):
    home = tmp_path / "home"
    cfg = cfg_of(home)
    con.execute("INSERT INTO silver_work_items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [D, "project:a", "project", "pipe-story", "pipe-story", "Code.exe", 1500, 5, "10:00", "11:00", None, "[]", "{}"])
    con.execute("INSERT INTO silver_work_items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [D, "project:b", "project", "billing", "billing", "Code.exe", 60, 1, "10:00", "10:01", None, "[]", "{}"])
    note_row(con, "n1", "2026-11-26", "Besok gua harus ngerapihin repo pipe-story. Terus jangan lupa cek billing.")
    todos.build(con, cfg, home, D, log=lambda *a: None)
    by = {t["text"].split()[-1]: t for t in todos.listing(home)}
    assert by["pipe-story"]["suggested"]["kind"] == "activity"
    assert by["billing"]["suggested"] is None  # a minute is not "clearly"


def test_not_suggested_before_due_day_or_after_not_yet(tmp_path, con):
    home = tmp_path / "home"
    cfg = cfg_of(home)
    con.execute("INSERT INTO silver_work_items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [D, "project:a", "project", "pipe-story", "pipe-story", "Code.exe", 1500, 5, "10:00", "11:00", None, "[]", "{}"])
    note_row(con, "n1", "2026-11-27", "Besok gua harus ngerapihin repo pipe-story.")
    todos.build(con, cfg, home, D, log=lambda *a: None)  # due 28th, built day is the 27th
    assert todos.listing(home)[0]["suggested"] is None
    d2 = date(2026, 11, 28)
    con.execute("UPDATE silver_work_items SET story_date = ?", [d2])
    todos.build(con, cfg, home, d2, log=lambda *a: None)
    [t] = todos.listing(home)
    assert t["suggested"]
    todos.set_status(home, t["id"], "open")  # "not yet"
    todos.build(con, cfg, home, d2, log=lambda *a: None)
    assert todos.listing(home)[0]["suggested"] is None


def test_yesterday_states(tmp_path, con):
    home = tmp_path / "home"
    cfg = cfg_of(home)
    note_row(con, "n1", "2026-11-26", "Besok gua harus kirim invoice. Jangan lupa bayar listrik. Gua mau beresin kamar.")
    todos.build(con, cfg, home, D, log=lambda *a: None)
    ids = {t["text"].split()[-1]: t["id"] for t in todos.listing(home)}
    todos.set_status(home, ids["invoice"], "done")
    doc = todos.load(home)
    next(t for t in doc["todos"] if t["id"] == ids["listrik"])["suggested"] = {"kind": "note", "detail": "x", "day": "2026-11-27"}
    todos.save(home, doc)
    st = {t["text"].split()[-1]: t["state"] for t in todos.yesterday(home, D)}
    assert st == {"invoice": "done", "listrik": "suggested", "kamar": "not_yet"}
    assert sorted(k["text"].split()[-1] for k in todos.kept_for_input(home, D)) == ["invoice", "listrik"]  # never the missed one


# -------------------------------------------------------- phone ticks --


def test_phone_ticks_latest_wins(tmp_path):
    home = tmp_path / "home"
    t = todos.add(home, "Telpon bank", D)
    ms = todos.load(home)["todos"][0]["updated_ms"]
    box = todos.inbox(home)
    box.mkdir(parents=True)
    (box / "a.json").write_text(json.dumps({"id": t["id"], "status": "done", "updated_ms": ms + 5}))
    assert todos.listing(home)[0]["status"] == "done"
    # the PC reopens it later; an older tick arriving afterwards does not undo that
    todos.set_status(home, t["id"], "open", ms + 100)
    (box / "b.json").write_text(json.dumps({"id": t["id"], "status": "done", "updated_ms": ms + 50}))
    (box / "c.json").write_text("not json")
    assert todos.listing(home)[0]["status"] == "open"
    assert list(box.glob("*.json")) == []
