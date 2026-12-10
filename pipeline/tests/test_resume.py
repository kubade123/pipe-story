"""\"Terakhir lo di sini\" card (resume.py): picking rows (dedupe, denylist, time window),
path lookup (Recent .lnk targets, VS Code workspaces) and the whole card from a database."""

import json
import struct
from datetime import date, datetime, timedelta

import pytest

from pipestory import db, resume
from pipestory.config import Config, Paths

T0 = datetime(2026, 11, 26, 16, 0)  # the last minute of the day's activity is T0 + 60 min


def seg(min_from_start, dur, app, title, state="active"):
    s = T0 + timedelta(minutes=min_from_start)
    return (s, s + timedelta(minutes=dur), app, title, state)


@pytest.fixture
def cfg(home):
    c = Config.load(home)
    c.denylist_apps = ["KeePass*.exe"]
    c.denylist_domains = ["mybank.com"]
    c.denylist_title_patterns = ["secret project"]
    return c


def test_items_newest_first_dedupe_and_cap(cfg):
    segs = [
        seg(0, 5, "Code.exe", "a.py - alpha - Visual Studio Code"),
        seg(5, 5, "Code.exe", "b.py - alpha - Visual Studio Code"),
        seg(10, 5, "Code.exe", "a.py - alpha - Visual Studio Code"),  # same file and project again
        seg(15, 5, "Code.exe", "c.py - beta - Visual Studio Code"),
    ]
    items = resume.pick_items(segs, cfg)
    assert [(i["kind"], i["name"]) for i in items] == [("project", "beta"), ("file", "c.py"), ("project", "alpha"), ("file", "a.py"), ("file", "b.py")]
    many = [seg(i, 1, "Code.exe", f"f{i}.py - p{i} - Visual Studio Code") for i in range(10)]
    assert len(resume.pick_items(many, cfg)) == resume.MAX_ITEMS


def test_items_skip_denylisted_app_title_and_browser_files(cfg):
    segs = [
        seg(0, 5, "KeePassXC.exe", "vault.kdbx notes.txt - KeePass"),
        seg(5, 5, "Code.exe", "plan.md - Secret Project - Visual Studio Code"),
        seg(10, 5, "chrome.exe", "report.pdf - Google Chrome"),
        seg(15, 5, "Code.exe", "[redacted]"),
        seg(20, 5, "WINWORD.EXE", "notes.docx - Word"),
    ]
    assert [i["name"] for i in resume.pick_items(segs, cfg)] == ["notes.docx"]


def test_sites_dedupe_denylist_cap_and_private(cfg):
    v = lambda m, url, dom, title="T": (T0 + timedelta(minutes=m), url, dom, title)  # noqa: E731
    visits = [
        v(0, "https://github.com/a/b", "github.com", "repo"),
        v(1, "https://mybank.com/home", "mybank.com", "bank"),
        v(2, "https://github.com/a/b/", "github.com", "repo again"),  # same address
        v(3, "https://docs.python.org/3/", "docs.python.org", "Python docs"),
        v(4, "https://x.com/doc/1234567", "x.com", "private doc"),  # ID-like path: hidden
        v(5, "http://10.1.2.3/admin", "10.1.2.3", "router"),
        v(6, "https://wiki.corp.acme.local/p", "wiki.corp.acme.local", "wiki"),
        v(7, "https://ok.dev/secret-project-notes", "ok.dev", "Secret Project notes"),
    ]
    sites = resume.pick_sites(visits, cfg)
    assert [s["url"] for s in sites] == ["https://docs.python.org/3/", "https://github.com/a/b/"]
    assert sites[0]["title"] == "Python docs"
    many = [v(i, f"https://s{i}.dev/", f"s{i}.dev") for i in range(20)]
    out = resume.pick_sites(many, cfg)
    assert len(out) == resume.MAX_SITES and out[0]["domain"] == "s19.dev"


def test_apps_denylist_dedupe(cfg):
    segs = [seg(0, 5, "Code.exe", "x"), seg(5, 5, "KeePass.exe", "x"), seg(10, 5, "chrome.exe", "x"), seg(15, 5, "Code.exe", "x"), seg(20, 1, "explorer.exe", "x")]
    assert [a["name"] for a in resume.pick_apps(segs, cfg)] == ["VS Code", "Chrome"]


def test_idle_segments_do_not_count(cfg):
    out = resume.pick([seg(0, 5, "Code.exe", "a.py - alpha - Visual Studio Code", "idle")], [], cfg)
    assert out["items"] == [] and out["apps"] == []


def lnk(target: str) -> bytes:
    """A minimal Windows shortcut with a LinkInfo block (ANSI + Unicode local base path)."""
    base_a = target.encode("cp1252") + b"\0"
    base_u = target.encode("utf-16-le") + b"\0\0"
    vol = struct.pack("<IIIII", 17, 3, 0, 16, 0) + b"\0"  # VolumeID: size, type, serial, label offset
    hdr = 0x24
    vol_off = hdr
    a_off = vol_off + len(vol)
    suf_a = a_off + len(base_a)
    u_off = suf_a + 1
    suf_u = u_off + len(base_u)
    body = vol + base_a + b"\0" + base_u + b"\0\0"
    size = hdr + len(body)
    info = struct.pack("<IIIIIIIII", size, hdr, 1, vol_off, a_off, 0, suf_a, u_off, suf_u) + body
    header = struct.pack("<I16sI", 0x4C, b"\x01\x14\x02" + b"\0" * 13, 2) + b"\0" * (76 - 24)
    return header + info


def test_parse_lnk_target_ansi_and_unicode():
    assert resume.parse_lnk_target(lnk(r"C:\Users\me\Docs\report.docx")) == r"C:\Users\me\Docs\report.docx"
    assert resume.parse_lnk_target(lnk("C:\\Users\\me\\Doküman\\plan.md")) == "C:\\Users\\me\\Doküman\\plan.md"
    assert resume.parse_lnk_target(b"nope") is None
    assert resume.parse_lnk_target(lnk(r"C:\a\b.txt")[:90]) is None


def test_recent_targets_reads_folder(tmp_path):
    (tmp_path / "a.lnk").write_bytes(lnk(r"C:\x\a.txt"))
    (tmp_path / "broken.lnk").write_bytes(b"junk")
    (tmp_path / "note.txt").write_text("not a shortcut")
    assert resume.recent_targets(tmp_path) == [r"C:\x\a.txt"]


def test_vscode_folders(tmp_path):
    f = tmp_path / "storage.json"
    f.write_text(json.dumps({
        "profileAssociations": {"workspaces": {"file:///c%3A/Users/me/proj%20one": "__default__profile__", "vscode-remote://ssh-remote/x": "p"}},
        "backupWorkspaces": {"folders": [{"folderUri": "file:///c%3A/dev/beta"}, {"folderUri": "file:///c%3A/dev/beta"}]},
    }))
    assert resume.vscode_folders([f, tmp_path / "missing.json"]) == [r"c:\dev\beta", r"c:\Users\me\proj one"]


def test_lookup_unique_existing_only(cfg):
    ex = {r"C:\d\report.docx", r"C:\d\a.py", r"C:\e\a.py", r"C:\dev\beta", r"C:\run.exe"}
    lk = resume.Lookup([r"C:\d\report.docx", r"C:\d\a.py", r"C:\e\a.py", r"C:\gone\old.md", r"C:\run.exe"], [r"C:\dev\beta", r"C:\dev\alpha"], exists=lambda p: p in ex)
    assert lk.file("REPORT.docx") == r"C:\d\report.docx"
    assert lk.file("a.py") is None  # two different files with that name: no guessing
    assert lk.file("old.md") is None  # not on disk any more
    assert lk.file("run.exe") is None  # never offered
    assert lk.project("beta") == r"C:\dev\beta"
    assert lk.project("alpha") is None  # listed but gone


def test_items_get_path_only_when_resolved(cfg):
    lk = resume.Lookup([r"C:\d\report.docx"], [r"C:\dev\beta"], exists=lambda p: True)
    segs = [seg(0, 5, "WINWORD.EXE", "report.docx - Word"), seg(5, 5, "WINWORD.EXE", "other.docx - Word"), seg(10, 5, "Code.exe", "c.py - beta - Visual Studio Code")]
    by = {i["name"]: i for i in resume.pick_items(segs, cfg, lk)}
    assert by["report.docx"]["path"] == r"C:\d\report.docx" and by["beta"]["path"] == r"C:\dev\beta"
    assert "path" not in by["other.docx"] and "path" not in by["c.py"]


# ------------------------------------------------------------ whole card ---


def seed(home):
    con = db.connect(Paths(home).db)
    con.execute("DELETE FROM silver_activity_timeline")
    rows = [
        (1, date(2026, 11, 25), "win-test", datetime(2026, 11, 25, 10, 0), datetime(2026, 11, 25, 11, 0), "Code.exe", "old.py - old - Visual Studio Code", "active", 3600),
        # last active day: before the window, then the last hour
        (2, date(2026, 11, 26), "win-test", datetime(2026, 11, 26, 9, 0), datetime(2026, 11, 26, 9, 30), "Code.exe", "early.py - early - Visual Studio Code", "active", 1800),
        (3, date(2026, 11, 26), "win-test", datetime(2026, 11, 26, 15, 40), datetime(2026, 11, 26, 16, 30), "Code.exe", "late.py - late - Visual Studio Code", "active", 3000),
        (4, date(2026, 11, 26), "win-test", datetime(2026, 11, 26, 16, 30), datetime(2026, 11, 26, 16, 40), "chrome.exe", "Docs - Google Chrome", "active", 600),
        (5, date(2026, 11, 26), "android-x", datetime(2026, 11, 26, 20, 0), datetime(2026, 11, 26, 21, 0), "com.insta", "x", "active", 3600),  # phone: ignored
    ]
    con.executemany("INSERT INTO silver_activity_timeline (segment_id, story_date, device_id, start_utc, end_utc, app_key, title_scrubbed, state, duration_sec) VALUES (?,?,?,?,?,?,?,?,?)", rows)
    con.execute("DELETE FROM bronze_chrome_visits")
    con.execute(
        "INSERT INTO bronze_chrome_visits (visit_id, visit_utc, url, domain, page_title, story_date) VALUES "
        "(1, '2026-11-26 09:10:00', 'https://early.dev/', 'early.dev', 'early', '2026-11-26'),"
        "(2, '2026-11-26 16:35:00', 'https://docs.python.org/3/', 'docs.python.org', 'Python', '2026-11-26')"
    )
    con.close()
    ep = Paths(home).episodes
    ep.mkdir(parents=True, exist_ok=True)
    (ep / "2026-11-26.json").write_text(json.dumps({"story_date": "2026-11-26", "next_time": {"heading": "The partition fix returns", "body": "b"}}))


def test_build_card_window_and_next_time(home):
    seed(home)
    card = resume.build(home, date(2026, 11, 27), lookup=resume.Lookup())
    assert card["show"] and card["date"] == "2026-11-26"
    assert card["ended"] == "23:40"  # 16:40 UTC in the test config's +07:00
    assert [i["name"] for i in card["items"]] == ["late", "late.py"]  # nothing from before the last hour
    assert [s["domain"] for s in card["sites"]] == ["docs.python.org"]
    assert [a["name"] for a in card["apps"]] == ["Chrome", "VS Code"]
    assert card["next_time"] == "The partition fix returns"


def test_build_card_nothing_to_show(home):
    assert resume.build(home, date(2026, 11, 27))["show"] is False  # no database yet
    seed(home)
    assert resume.build(home, date(2026, 11, 26), lookup=resume.Lookup())["date"] == "2026-11-25"  # strictly before today
    assert resume.build(home, date(2026, 12, 30), lookup=resume.Lookup())["show"] is False  # too long ago
