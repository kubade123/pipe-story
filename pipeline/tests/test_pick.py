"""0.10.1 Settings pickers: the app and website sources (pipestory/pick.py)."""

from __future__ import annotations

import json
import struct
import subprocess
import sys
from datetime import date, datetime, timedelta

import pytest

from pipestory import db, pick
from pipestory.config import Config, Paths

TODAY = date(2026, 11, 30)
PC = "win-test000000001"
PHONE = "android-00000000000000aa"


def _db(home):
    con = db.connect(Paths(home).db)
    return con


def _fct(con, d, dev, app, active, passive=0):
    con.execute("INSERT INTO fct_app_usage_daily VALUES (?,?,?,?,?,0,0,1)", [d, dev, app, active, passive])


def _seg(con, d, dev, app, sec, state="active"):
    s = datetime(d.year, d.month, d.day, 10)
    con.execute(
        "INSERT INTO bronze_window_segments VALUES (1,?,?,?,?,?,NULL,?,?,'change','x',now())",
        [dev, "android" if dev.startswith("android-") else "collector", s, s + timedelta(seconds=sec), app, state, d],
    )


def _visit(con, d, domain, n=1):
    for _ in range(n):
        con.execute("INSERT INTO bronze_chrome_visits (domain, story_date, visit_utc) VALUES (?,?,?)", [domain, d, datetime(d.year, d.month, d.day, 9)])


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "PipeStory"
    h.mkdir()
    (h / "pipestory.toml").write_text('internal_hostnames = ["corp.example.local"]\n', encoding="utf-8")
    return h


def test_recorded_apps_sorted_by_time_this_week(home):
    con = _db(home)
    _fct(con, TODAY, PC, "chrome.exe", 3600, 600)  # 1h 10m this week
    _fct(con, TODAY - timedelta(days=3), PC, "Code.exe", 7200)  # 2h this week
    _fct(con, TODAY - timedelta(days=30), PC, "Code.exe", 3600)  # older: total only
    _fct(con, TODAY - timedelta(days=60), PC, "EXCEL.EXE", 9000)  # not this week at all
    _fct(con, TODAY - timedelta(days=120), PC, "Old.exe", 9000)  # outside 90 days
    # a day not built yet: bronze segments count (active + passive, not idle)
    _seg(con, TODAY - timedelta(days=1), PC, "Slack.exe", 300)
    _seg(con, TODAY - timedelta(days=1), PC, "Slack.exe", 120, "passive")
    _seg(con, TODAY - timedelta(days=1), PC, "Slack.exe", 999, "idle")
    # a built day's bronze rows are not counted twice
    _seg(con, TODAY, PC, "chrome.exe", 5000)
    pc, phone = pick.recorded_apps(con, TODAY)
    con.close()
    by = {a["key"]: a for a in pc}
    assert [a["key"] for a in pc] == ["Code.exe", "chrome.exe", "Slack.exe", "EXCEL.EXE"]
    assert by["Code.exe"] == {"key": "Code.exe", "name": "VS Code", "week_sec": 7200, "total_sec": 10800, "last_seen": "2026-11-27"}
    assert by["chrome.exe"]["name"] == "Chrome" and by["chrome.exe"]["week_sec"] == 4200
    assert by["Slack.exe"]["week_sec"] == 420
    assert by["EXCEL.EXE"]["week_sec"] == 0 and by["EXCEL.EXE"]["total_sec"] == 9000
    assert "Old.exe" not in by and phone == []


def test_phone_apps_are_separate_and_named(home):
    con = _db(home)
    _fct(con, TODAY, PHONE, "com.instagram.android", 1800)
    _seg(con, TODAY - timedelta(days=2), PHONE, "com.whatsapp", 600)
    con.execute("INSERT INTO dim_android_app VALUES ('com.kunzisoft.keepass.free', 'KeePassDX', ?, ?)", [PHONE, TODAY - timedelta(days=5)])
    con.execute("INSERT INTO dim_android_app VALUES ('com.ancient.app', 'Ancient', ?, ?)", [PHONE, TODAY - timedelta(days=200)])
    pc, phone = pick.recorded_apps(con, TODAY)
    con.close()
    assert pc == []
    assert [(a["key"], a["name"]) for a in phone] == [("com.instagram.android", "Instagram"), ("com.whatsapp", "WhatsApp"), ("com.kunzisoft.keepass.free", "KeePassDX")]


def test_sites_scrubbed_and_sorted_by_visits(home):
    con = _db(home)
    _visit(con, TODAY, "github.com", 5)
    _visit(con, TODAY - timedelta(days=40), "www.youtube.com", 9)  # www. folded, older
    _visit(con, TODAY, "youtube.com", 1)
    _visit(con, TODAY, "jira.corp.example.local", 50)  # internal host: never offered
    _visit(con, TODAY, "10.0.0.7", 50)  # IP host: never offered
    _visit(con, TODAY, "localhost:8080", 50)
    _visit(con, TODAY - timedelta(days=100), "ancient.example", 50)  # outside 90 days
    sites = pick.recorded_sites(con, Config.load(home), TODAY)
    con.close()
    assert [(s["key"], s["visits"], s["week_visits"]) for s in sites] == [("github.com", 5, 5), ("youtube.com", 10, 1)]


def test_sources_without_a_database_and_cli_json(home):
    out = pick.sources(home, TODAY, installed=False)
    assert out == {"apps": {"recorded": [], "installed": [], "phone": []}, "sites": [], "busy": False, "days": 90, "today": "2026-11-30"}
    con = _db(home)
    _fct(con, TODAY, PC, "chrome.exe", 60)
    _visit(con, TODAY, "github.com")
    con.close()
    r = subprocess.run([sys.executable, "-m", "pipestory", "pick", "sources", "--today", TODAY.isoformat(), "--no-installed"],
                       capture_output=True, text=True, env={**__import__("os").environ, "PIPESTORY_HOME": str(home)}, check=True)
    js = json.loads(r.stdout.strip().splitlines()[-1])
    assert js["apps"]["recorded"][0]["key"] == "chrome.exe" and js["sites"][0]["key"] == "github.com"


def test_busy_database_is_reported_not_fatal(home, monkeypatch):
    _db(home).close()
    import duckdb

    def locked(*a, **k):
        raise duckdb.IOException("locked by another process")

    monkeypatch.setattr(duckdb, "connect", locked)
    out = pick.sources(home, TODAY, installed=False)
    assert out["busy"] is True and out["apps"]["recorded"] == []


# --------------------------------------------------------------- shortcuts --


def make_lnk(target: str, unicode_info: bool = False, env: str | None = None) -> bytes:
    """A minimal MS-SHLLINK file: header, LinkInfo with a local base path (or only an
    EnvironmentVariableDataBlock)."""
    flags = 0x80  # IsUnicode
    body = b""
    if env is None:
        flags |= 0x02  # HasLinkInfo
        if unicode_info:
            hsize = 0x24
            base = target.encode("utf-16-le") + b"\0\0"
            fixed = 0x24
            ansi_base_off = fixed
            ansi = b"\0"  # empty ANSI path
            suf_off = ansi_base_off + len(ansi)
            suf = b"\0"
            ubase_off = suf_off + len(suf)
            usuf_off = ubase_off + len(base)
            usuf = b"\0\0"
            rest = ansi + suf + base + usuf
            size = fixed + len(rest)
            body = struct.pack("<IIIIIIIII", size, hsize, 1, 0, ansi_base_off, 0, suf_off, ubase_off, usuf_off) + rest
        else:
            hsize = 0x1C
            base = target.encode("latin-1") + b"\0"
            base_off = 0x1C
            suf_off = base_off + len(base)
            rest = base + b"\0"
            body = struct.pack("<IIIIIII", 0x1C + len(rest), hsize, 1, 0, base_off, 0, suf_off) + rest
    else:
        flags |= 0x200  # HasExpString
        a = env.encode("latin-1")[:259].ljust(260, b"\0")
        w = env.encode("utf-16-le")[:518].ljust(520, b"\0")
        body = struct.pack("<II", 0x314, 0xA0000001) + a + w + struct.pack("<I", 0)
    header = struct.pack("<I", 0x4C) + b"\x01\x14\x02\x00\x00\x00\x00\x00\xc0\x00\x00\x00\x00\x00\x00\x46" + struct.pack("<I", flags)
    header = header.ljust(0x4C, b"\0")
    return header + body


def test_lnk_targets():
    assert pick.lnk_target(make_lnk(r"C:\Program Files\Google\Chrome\Application\chrome.exe")) == r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    assert pick.lnk_target(make_lnk(r"C:\Program Files\Fiddle\Fiddle.exe", unicode_info=True)) == r"C:\Program Files\Fiddle\Fiddle.exe"
    assert pick.lnk_target(make_lnk("", env=r"C:\Tools\KeePassXC\KeePassXC.exe")) == r"C:\Tools\KeePassXC\KeePassXC.exe"
    assert pick.lnk_target(b"not a shortcut") is None
    assert pick.lnk_target(make_lnk(r"C:\x.exe")[:0x50]) is None


def test_shortcut_apps(tmp_path):
    root = tmp_path / "Programs"
    (root / "Google").mkdir(parents=True)
    (root / "Google" / "Google Chrome.lnk").write_bytes(make_lnk(r"C:\Program Files\Google\Chrome\Application\chrome.exe"))
    (root / "Chrome copy.lnk").write_bytes(make_lnk(r"C:\Program Files\Google\Chrome\Application\chrome.exe"))  # duplicate exe
    (root / "Uninstall Foo.lnk").write_bytes(make_lnk(r"C:\Foo\unins000.exe"))
    (root / "Manual.lnk").write_bytes(make_lnk(r"C:\Foo\manual.pdf"))
    (root / "KeePassXC.lnk").write_bytes(make_lnk(r"C:\Tools\KeePassXC\KeePassXC.exe", unicode_info=True))
    apps = pick.shortcut_apps([root, tmp_path / "missing"])
    assert sorted((a["key"], a["name"]) for a in apps) == [("KeePassXC.exe", "KeePassXC"), ("chrome.exe", "Chrome copy")]


MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10" xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10">
  <Identity Name="Microsoft.WindowsCalculator" Publisher="CN=Microsoft" Version="11.2" />
  <Properties><DisplayName>ms-resource:AppStoreName</DisplayName><Logo>Assets\\StoreLogo.png</Logo></Properties>
  <Applications>
    <Application Id="App" Executable="CalculatorApp.exe" EntryPoint="CalculatorApp.App">
      <uap:VisualElements DisplayName="ms-resource:AppName" Square44x44Logo="Assets\\CalculatorAppList.png" Square150x150Logo="Assets\\Med.png" />
    </Application>
    <Application Id="Hidden" Executable="Hidden.exe">
      <uap:VisualElements DisplayName="Hidden" AppListEntry="none" Square44x44Logo="x.png" />
    </Application>
  </Applications>
</Package>"""


def test_manifest_apps(tmp_path):
    apps = pick.manifest_apps(MANIFEST, tmp_path)
    assert apps == [{"key": "CalculatorApp.exe", "name": "Windows Calculator", "logo": str(tmp_path / "Assets\\CalculatorAppList.png")}]
    named = MANIFEST.replace('DisplayName="ms-resource:AppName"', 'DisplayName="Calculator"')
    assert pick.manifest_apps(named)[0]["name"] == "Calculator"
    assert pick.manifest_apps(MANIFEST.replace("<Properties>", "<Properties><Framework>true</Framework>")) == []


def test_logo_scale_variants(tmp_path):
    (tmp_path / "Assets").mkdir()
    (tmp_path / "Assets" / "Logo.scale-200.png").write_bytes(b"x" * 20)
    (tmp_path / "Assets" / "Logo.targetsize-32.png").write_bytes(b"y" * 10)
    assert pick._logo_file(str(tmp_path / "Assets" / "Logo.png")).name == "Logo.targetsize-32.png"
    assert pick._logo_file(str(tmp_path / "Nope" / "Logo.png")) is None


def test_png_encoder_round_trip():
    png = pick._png(2, 1, bytes([255, 0, 0, 255, 0, 255, 0, 128]))
    assert png.startswith(b"\x89PNG\r\n\x1a\n") and b"IHDR" in png and png.endswith(b"IEND\xaeB`\x82")
    assert pick._data_uri(png).startswith("data:image/png;base64,")
    assert pick._data_uri(b"x" * (pick.ICON_MAX_BYTES + 1)) is None


def test_not_windows_has_no_installed_apps():
    if sys.platform == "win32":
        pytest.skip("Windows lists real programs")
    assert pick.installed_apps() == [] and pick.app_paths_apps() == [] and pick.uwp_apps() == []


@pytest.mark.skipif(sys.platform != "win32", reason="the Windows shell and registry")
def test_installed_apps_on_windows():
    apps = pick.installed_apps()
    keys = {a["key"].lower() for a in apps}
    assert keys, "no installed programs found"
    assert all(a["name"] and a["key"].lower().endswith(".exe") for a in apps)
    # notepad has an icon everywhere; any icon must be a small PNG data: URI
    png = pick.exe_icon_png(r"C:\Windows\System32\notepad.exe")
    assert png and png.startswith(b"\x89PNG")
    assert all(a["icon"].startswith("data:image/png;base64,") for a in apps if "icon" in a)
