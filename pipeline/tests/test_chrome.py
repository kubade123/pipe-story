import sqlite3
from datetime import date

from chrome_fixture import local, make_user_data

from pipestory import db
from pipestory.config import Config
from pipestory.ingest import clean_url, find_profiles, ingest_chrome


def test_find_profiles(tmp_path):
    ud = make_user_data(tmp_path / "User Data")
    assert find_profiles(ud) == [("Default", "Person 1"), ("Profile 1", "Work")]


def test_clean_url():
    assert clean_url("https://www.YouTube.com/watch?v=1#t=3") == ("https://www.youtube.com/watch", "youtube.com")
    assert clean_url("chrome://settings") == (None, None)
    assert clean_url("file:///C:/Users/me/doc.pdf") == (None, None)


def test_chrome_ingest(tmp_path):
    ud = make_user_data(tmp_path / "User Data")
    cfg = Config.from_dict({"timezone": "+07:00", "denylist_domains": ["mybank.com"]})
    con = db.connect(tmp_path / "t.duckdb")
    r = ingest_chrome(con, cfg, ud, "dev", date(2026, 11, 27))
    assert r.status == "ok", r.message
    rows = con.execute("SELECT profile, visit_utc, url, domain, page_title FROM bronze_chrome_visits ORDER BY visit_utc").fetchall()
    assert len(rows) == 15
    # UTC conversion: 09:01 Jakarta = 02:01 UTC
    assert rows[0][1] == local(27, "09:01")
    assert rows[0][3] == "stackoverflow.com"
    # query strings and fragments never stored
    assert all("?" not in r[2] and "#" not in r[2] for r in rows)
    assert not any("mybank" in r[2] for r in rows)
    assert not any(r[2].startswith("chrome://") for r in rows)
    assert {r[0] for r in rows} == {"Person 1", "Work"}
    assert "denylisted=1" in r.message and "skipped_non_page=2" in r.message
    # idempotent per story_date
    ingest_chrome(con, cfg, ud, "dev", date(2026, 11, 27))
    assert con.execute("SELECT count(*) FROM bronze_chrome_visits").fetchone()[0] == 15


def test_never_touches_live_db(tmp_path):
    """The live History is only copied: an exclusive lock held on it does not
    stop ingest, and its bytes are unchanged afterwards."""
    ud = make_user_data(tmp_path / "User Data")
    live = ud / "Default" / "History"
    before = live.read_bytes()
    holder = sqlite3.connect(live)
    holder.execute("BEGIN EXCLUSIVE")
    try:
        cfg = Config.from_dict({"timezone": "+07:00"})
        con = db.connect(tmp_path / "t.duckdb")
        r = ingest_chrome(con, cfg, ud, "dev", date(2026, 11, 27))
        assert r.rows_out > 0
    finally:
        holder.rollback()
        holder.close()
    assert live.read_bytes() == before


def test_no_chrome_is_skipped(tmp_path):
    cfg = Config.from_dict({"timezone": "+07:00"})
    con = db.connect(tmp_path / "t.duckdb")
    r = ingest_chrome(con, cfg, tmp_path / "nothing", "dev", date(2026, 11, 27))
    assert r.status == "skipped"
