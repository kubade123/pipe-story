"""Sources for the Settings pickers (0.10.1): the apps and websites the owner can choose
from instead of typing exe names and domains.

`pipestory pick sources` answers one JSON object for the app (Settings › Privacy,
Capture, Storytellers; the first-run wizard):

    {"apps": {"recorded": [...], "installed": [...], "phone": [...]},
     "sites": [...], "busy": false, "days": 90}

- recorded: PC apps in the owner's own data (fct_app_usage_daily, else bronze segments)
  of the last 90 story days, with active + passive seconds this week and in total;
- phone: the same for the Android companion's apps (device `android-...`), plus apps the
  phone reported a label for (dim_android_app);
- installed: Windows only, from this PC: Start menu shortcuts (.lnk targets), the
  registry's App Paths and the Store (UWP) packages of the current user, with an icon
  where Windows has one (a small PNG as a data: URI);
- sites: domains from the Chrome history already ingested, scrubbed like everywhere else
  (internal host names and IP hosts are left out), by visits.

Everything stays on this PC: this module reads local files and the local database, and
its answer goes only to the app on stdout. Nothing here is sent to an LLM. The app merges
and searches the lists itself (app/src/lib/settings/pick.ts)."""

from __future__ import annotations

import base64
import os
import re
import struct
import sys
import zlib
from datetime import date, timedelta
from pathlib import Path

from .config import Config, Paths
from .scrub import Scrubber
from .sources import android

DAYS = 90
MAX_SITES = 500
MAX_ICONS = 400
ICON_MAX_BYTES = 48_000
# installers, help files and the like are not apps anyone wants to pick
R_HOST = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
R_SKIP = re.compile(r"(?i)(unins\d*|uninstall|setup|install|update|updater|helper|crashpad|crashreporter|readme|help|license|documentation)")


# ----------------------------------------------------------- recorded data --


def _connect(home: Path):
    """Read-only; None while a build holds the file (the answer then says busy)."""
    p = Paths(home).db
    if not p.exists():
        return None, False
    try:
        import duckdb  # noqa: PLC0415

        return duckdb.connect(str(p), read_only=True), False
    except Exception:  # noqa: BLE001 - locked by a running build
        return None, True


def _usage_rows(con, since: date, week: date) -> list[tuple]:
    """(app_key, device_id, week_sec, total_sec, last_date) of the last DAYS story days:
    the daily facts where a day was built, the bronze segments of days not built yet."""
    sql = """
        WITH f AS (
            SELECT story_date, device_id, app_key, coalesce(active_sec, 0) + coalesce(passive_sec, 0) AS sec
            FROM fct_app_usage_daily WHERE story_date >= ?),
        b AS (
            SELECT story_date, device_id, app_key, sum(epoch(end_utc - start_utc)) AS sec
            FROM bronze_window_segments
            WHERE story_date >= ? AND state IN ('active', 'passive') AND end_utc > start_utc
              AND story_date NOT IN (SELECT DISTINCT story_date FROM f)
            GROUP BY ALL),
        u AS (SELECT * FROM f UNION ALL SELECT * FROM b)
        SELECT app_key, device_id,
               sum(CASE WHEN story_date >= ? THEN sec ELSE 0 END), sum(sec), max(story_date)
        FROM u WHERE app_key IS NOT NULL AND app_key <> ''
        GROUP BY 1, 2"""
    try:
        return con.execute(sql, [since, since, week]).fetchall()
    except Exception:  # noqa: BLE001 - an old file without one of the tables
        return []


def recorded_apps(con, today: date, days: int = DAYS) -> tuple[list[dict], list[dict]]:
    """(PC apps, phone apps) seen in the owner's data, most used this week first."""
    from .story import app_name  # noqa: PLC0415

    since, week = today - timedelta(days=days - 1), today - timedelta(days=6)
    android.load_labels(con)
    pc: dict[str, dict] = {}
    phone: dict[str, dict] = {}
    for app, dev, wk, tot, last in _usage_rows(con, since, week):
        is_phone = android.is_phone(dev) or android.is_package(app)
        bucket = phone if is_phone else pc
        k = app.lower()
        it = bucket.get(k) or {"key": app, "name": app_name(app), "week_sec": 0, "total_sec": 0, "last_seen": None}
        it["week_sec"] += int(wk or 0)
        it["total_sec"] += int(tot or 0)
        ls = last.isoformat() if last else None
        it["last_seen"] = max(filter(None, [it["last_seen"], ls]), default=None)
        bucket[k] = it
    # phone apps with a launcher label but no time in the window (opened for seconds)
    try:
        for pkg, label, last in con.execute("SELECT package, label, max(last_seen) FROM dim_android_app WHERE last_seen >= ? GROUP BY 1, 2", [since]).fetchall():
            if pkg and pkg.lower() not in phone:
                phone[pkg.lower()] = {"key": pkg, "name": label or android.display_name(pkg), "week_sec": 0, "total_sec": 0, "last_seen": last.isoformat() if last else None}
    except Exception:  # noqa: BLE001
        pass
    order = lambda x: (-x["week_sec"], -x["total_sec"], x["name"].lower())  # noqa: E731
    return sorted(pc.values(), key=order), sorted(phone.values(), key=order)


def recorded_sites(con, cfg: Config, today: date, days: int = DAYS, limit: int = MAX_SITES) -> list[dict]:
    """Chrome domains of the last DAYS days, by visits; scrubbed (no internal hosts, no IPs)."""
    since, week = today - timedelta(days=days - 1), today - timedelta(days=6)
    try:
        rows = con.execute(
            "SELECT lower(domain), count(*), count(*) FILTER (WHERE story_date >= ?), max(story_date) "
            "FROM bronze_chrome_visits WHERE story_date >= ? AND domain IS NOT NULL AND domain <> '' GROUP BY 1",
            [week, since],
        ).fetchall()
    except Exception:  # noqa: BLE001
        return []
    sc = Scrubber(cfg.internal_hostnames)
    out: dict[str, dict] = {}
    for dom, visits, wk, last in rows:
        d = sc.scrub_host(dom.rstrip("."))
        if not d or d != dom.rstrip(".") or not R_HOST.match(d):
            continue  # an internal host, an IP address, localhost:8080: never offered
        d = d[4:] if d.startswith("www.") else d
        it = out.setdefault(d, {"key": d, "name": d, "visits": 0, "week_visits": 0, "last_seen": None})
        it["visits"] += int(visits)
        it["week_visits"] += int(wk)
        ls = last.isoformat() if last else None
        it["last_seen"] = max(filter(None, [it["last_seen"], ls]), default=None)
    return sorted(out.values(), key=lambda x: (-x["week_visits"], -x["visits"], x["key"]))[:limit]


# ------------------------------------------------------------ Windows: .lnk --


def lnk_target(data: bytes) -> str | None:
    """The target path of a Windows shortcut (MS-SHLLINK): LinkInfo's local base path +
    suffix, else the environment-variable block (%ProgramFiles%\\...). None for
    advertised (MSI) shortcuts and anything unreadable."""
    try:
        if len(data) < 0x4C or struct.unpack_from("<I", data, 0)[0] != 0x4C:
            return None
        flags = struct.unpack_from("<I", data, 0x14)[0]
        pos = 0x4C
        if flags & 0x01:  # HasLinkTargetIDList
            pos += 2 + struct.unpack_from("<H", data, pos)[0]
        target = None
        if flags & 0x02:  # HasLinkInfo
            li = pos
            size, hsize, liflags = struct.unpack_from("<III", data, li)
            if liflags & 0x01:  # VolumeIDAndLocalBasePath
                base_off, suf_off = struct.unpack_from("<I", data, li + 16)[0], struct.unpack_from("<I", data, li + 24)[0]
                if hsize >= 0x24:
                    ub, us = struct.unpack_from("<II", data, li + 28)
                    base, suf = _wstr(data, li + ub), _wstr(data, li + us)
                else:
                    base, suf = _cstr(data, li + base_off), _cstr(data, li + suf_off)
                if base:
                    target = base + (suf or "")
            pos += size
        if not target:
            target = _env_block(data, flags, pos)
        return target or None
    except (struct.error, IndexError, UnicodeDecodeError):
        return None


def _cstr(b: bytes, off: int) -> str:
    end = b.index(b"\0", off)
    return b[off:end].decode("mbcs" if sys.platform == "win32" else "latin-1", errors="replace")


def _wstr(b: bytes, off: int) -> str:
    end = off
    while b[end : end + 2] != b"\0\0":
        end += 2
    return b[off:end].decode("utf-16-le")


def _env_block(data: bytes, flags: int, pos: int) -> str | None:
    # skip StringData (each: 2-byte count of characters, UTF-16 when IsUnicode)
    unicode = bool(flags & 0x80)
    for bit in (0x04, 0x08, 0x10, 0x20, 0x40):  # name, relative path, working dir, arguments, icon
        if flags & bit:
            n = struct.unpack_from("<H", data, pos)[0]
            pos += 2 + n * (2 if unicode else 1)
    while pos + 8 <= len(data):
        size, sig = struct.unpack_from("<II", data, pos)
        if size < 8:
            break
        if sig == 0xA0000001 and size >= 0x314:  # EnvironmentVariableDataBlock
            w = data[pos + 8 + 260 : pos + 8 + 260 + 520]
            s = w.decode("utf-16-le", errors="ignore").split("\0")[0] or data[pos + 8 : pos + 268].split(b"\0")[0].decode("latin-1")
            return os.path.expandvars(s) if s else None
        pos += size
    return None


def start_menu_dirs() -> list[Path]:
    out = []
    for env in ("ProgramData", "APPDATA"):
        v = os.environ.get(env)
        if v:
            out.append(Path(v) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    return out


def shortcut_apps(dirs: list[Path] | None = None) -> list[dict]:
    """Start menu shortcuts that start a program: [{key: exe, name, path}]."""
    out: dict[str, dict] = {}
    for root in dirs if dirs is not None else start_menu_dirs():
        if not root.is_dir():
            continue
        for lnk in sorted(root.rglob("*.lnk")):
            name = lnk.stem
            if R_SKIP.search(name):
                continue
            try:
                target = lnk_target(lnk.read_bytes()[:65536])
            except OSError:
                continue
            if not target or not target.lower().endswith(".exe"):
                continue
            exe = re.split(r"[\\/]", target)[-1]
            if R_SKIP.search(exe) or exe.lower() in out:
                continue
            out[exe.lower()] = {"key": exe, "name": name, "path": target}
    return list(out.values())


# -------------------------------------------------- Windows: registry, UWP --


def app_paths_apps() -> list[dict]:
    """HKLM/HKCU ...\\App Paths\\<exe>: programs that registered their exe name."""
    if sys.platform != "win32":
        return []
    import winreg  # noqa: PLC0415

    from .story import FRIENDLY_APPS  # noqa: PLC0415

    out: dict[str, dict] = {}
    sub = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            k = winreg.OpenKey(hive, sub)
        except OSError:
            continue
        with k:
            i = 0
            while True:
                try:
                    exe = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                if not exe.lower().endswith(".exe") or R_SKIP.search(exe) or exe.lower() in out:
                    continue
                path = ""
                try:
                    with winreg.OpenKey(k, exe) as e:
                        path = str(winreg.QueryValueEx(e, "")[0] or "").strip().strip('"')
                except OSError:
                    pass
                path = os.path.expandvars(path)
                if path and not Path(path).exists():
                    continue  # uninstalled long ago, the key stayed
                out[exe.lower()] = {"key": exe, "name": FRIENDLY_APPS.get(exe.lower()) or exe[:-4], "path": path or None}
    return list(out.values())


R_MANIFEST_APP = re.compile(r"<Application\b([^>]*)>(.*?)</Application>", re.S | re.I)
R_ATTR = re.compile(r'([\w:]+)\s*=\s*"([^"]*)"')


def manifest_apps(xml: str, root: Path | None = None) -> list[dict]:
    """The apps of one AppxManifest.xml: [{key: exe, name, logo}] (frameworks and apps
    hidden from the Start menu left out)."""
    if re.search(r"<Framework>\s*true\s*</Framework>", xml, re.I):
        return []
    pkg_name = re.search(r"<DisplayName>([^<]*)</DisplayName>", xml)
    ident = re.search(r"<Identity\b[^>]*\bName=\"([^\"]+)\"", xml)
    out = []
    for attrs, body in R_MANIFEST_APP.findall(xml):
        a = dict(R_ATTR.findall(attrs))
        exe = a.get("Executable", "")
        if not exe.lower().endswith(".exe"):
            continue
        ve = re.search(r"<[\w:]*VisualElements\b([^>]*)>", body) or re.search(r"<[\w:]*VisualElements\b([^>]*)/>", body)
        va = dict(R_ATTR.findall(ve.group(1))) if ve else {}
        if va.get("AppListEntry", "").lower() == "none":
            continue
        name = next((n for n in (va.get("DisplayName"), pkg_name.group(1) if pkg_name else None) if n and not n.startswith("ms-resource:")), None)
        if not name:
            name = _humanize_identity(ident.group(1) if ident else exe[:-4])
        logo = va.get("Square44x44Logo") or va.get("Square150x150Logo")
        out.append({"key": exe.split("\\")[-1], "name": name, "logo": str(root / logo) if root and logo else None})
    return out


def _humanize_identity(s: str) -> str:
    """Microsoft.WindowsCalculator -> Windows Calculator."""
    last = s.split(".")[-1]
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", last).strip() or s


def uwp_apps() -> list[dict]:
    """Store apps of the current user (the package repository in HKCU)."""
    if sys.platform != "win32":
        return []
    import winreg  # noqa: PLC0415

    sub = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
    out: dict[str, dict] = {}
    try:
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub)
    except OSError:
        return []
    with k:
        i = 0
        while True:
            try:
                full = winreg.EnumKey(k, i)
            except OSError:
                break
            i += 1
            try:
                with winreg.OpenKey(k, full) as p:
                    root = Path(str(winreg.QueryValueEx(p, "PackageRootFolder")[0]))
                xml = (root / "AppxManifest.xml").read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for a in manifest_apps(xml, root):
                if a["key"].lower() not in out and not R_SKIP.search(a["key"]):
                    out[a["key"].lower()] = a
    return list(out.values())


def _logo_file(logo: str) -> Path | None:
    """Store logos are named Logo.png but stored as Logo.scale-100.png, .targetsize-32.png..."""
    p = Path(logo)
    if p.exists():
        return p
    if not p.parent.is_dir():
        return None
    cands = sorted(p.parent.glob(f"{p.stem}.*{p.suffix}"), key=lambda x: ("targetsize-32" not in x.name, "scale-100" not in x.name, x.stat().st_size))
    return cands[0] if cands else None


# ------------------------------------------------------------ Windows: icons --


def _png(w: int, h: int, rgba: bytes) -> bytes:
    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    raw = b"".join(b"\0" + rgba[y * w * 4 : (y + 1) * w * 4] for y in range(h))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def exe_icon_png(path: str) -> bytes | None:
    """The program's own icon (32 px) as PNG, read with the Windows shell (ctypes)."""
    if sys.platform != "win32" or not path:
        return None
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes as W  # noqa: PLC0415

    class ICONINFO(ctypes.Structure):
        _fields_ = [("fIcon", W.BOOL), ("xHotspot", W.DWORD), ("yHotspot", W.DWORD), ("hbmMask", ctypes.c_void_p), ("hbmColor", ctypes.c_void_p)]

    class BITMAP(ctypes.Structure):
        _fields_ = [("bmType", W.LONG), ("bmWidth", W.LONG), ("bmHeight", W.LONG), ("bmWidthBytes", W.LONG), ("bmPlanes", W.WORD), ("bmBitsPixel", W.WORD), ("bmBits", ctypes.c_void_p)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG), ("biPlanes", W.WORD), ("biBitCount", W.WORD), ("biCompression", W.DWORD),
                    ("biSizeImage", W.DWORD), ("biXPelsPerMeter", W.LONG), ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD), ("biClrImportant", W.DWORD)]

    shell32, user32, gdi32 = ctypes.windll.shell32, ctypes.windll.user32, ctypes.windll.gdi32
    shell32.ExtractIconExW.argtypes = [W.LPCWSTR, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p), W.UINT]
    shell32.ExtractIconExW.restype = W.UINT
    user32.GetIconInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(ICONINFO)]
    user32.DestroyIcon.argtypes = [ctypes.c_void_p]
    user32.GetDC.argtypes = [ctypes.c_void_p]
    user32.GetDC.restype = ctypes.c_void_p
    user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.GetObjectW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, W.UINT, W.UINT, ctypes.c_void_p, ctypes.c_void_p, W.UINT]
    gdi32.DeleteObject.argtypes = [ctypes.c_void_p]

    hicon = ctypes.c_void_p()
    if not shell32.ExtractIconExW(path, 0, ctypes.byref(hicon), None, 1) or not hicon.value:
        return None
    try:
        ii = ICONINFO()
        if not user32.GetIconInfo(hicon, ctypes.byref(ii)):
            return None
        try:
            if not ii.hbmColor:
                return None
            bm = BITMAP()
            gdi32.GetObjectW(ii.hbmColor, ctypes.sizeof(bm), ctypes.byref(bm))
            w, h = bm.bmWidth, bm.bmHeight
            if not (0 < w <= 256 and 0 < h <= 256):
                return None
            bih = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
            buf = ctypes.create_string_buffer(w * h * 4)
            hdc = user32.GetDC(None)
            try:
                if not gdi32.GetDIBits(hdc, ii.hbmColor, 0, h, buf, ctypes.byref(bih), 0):
                    return None
            finally:
                user32.ReleaseDC(None, hdc)
            bgra = bytearray(buf.raw)
            no_alpha = not any(bgra[3::4])
            for i in range(0, len(bgra), 4):
                bgra[i], bgra[i + 2] = bgra[i + 2], bgra[i]
                if no_alpha:
                    bgra[i + 3] = 255
            return _png(w, h, bytes(bgra))
        finally:
            for hb in (ii.hbmColor, ii.hbmMask):
                if hb:
                    gdi32.DeleteObject(hb)
    finally:
        user32.DestroyIcon(hicon)


def _data_uri(png: bytes | None) -> str | None:
    if not png or len(png) > ICON_MAX_BYTES:
        return None
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def installed_apps(icons: bool = True) -> list[dict]:
    """Programs installed on this PC (Windows; empty elsewhere): [{key, name, icon?}]."""
    if sys.platform != "win32":
        return []
    out: dict[str, dict] = {}
    for src in (shortcut_apps(), uwp_apps(), app_paths_apps()):
        for a in src:
            k = a["key"].lower()
            if k in out:
                out[k].setdefault("path", a.get("path"))
                continue
            out[k] = dict(a)
    n = 0
    for a in sorted(out.values(), key=lambda x: x["name"].lower()):
        path, logo = a.pop("path", None), a.pop("logo", None)
        if icons and n < MAX_ICONS:
            try:
                png = exe_icon_png(path) if path else None
                if png is None and logo and (f := _logo_file(logo)):
                    png = f.read_bytes()
            except (OSError, ValueError):
                png = None
            if (uri := _data_uri(png)) is not None:
                a["icon"] = uri
                n += 1
    return sorted(out.values(), key=lambda x: x["name"].lower())


# ----------------------------------------------------------------- answer --


def sources(home: Path, today: date | None = None, installed: bool = True, icons: bool = True) -> dict:
    try:
        cfg = Config.load(home)
    except Exception:  # noqa: BLE001 - a broken settings file still gets a picker
        cfg = Config()
    today = today or cfg.clock.today()
    con, busy = _connect(home)
    pc, phone, sites = [], [], []
    if con is not None:
        try:
            pc, phone = recorded_apps(con, today)
            sites = recorded_sites(con, cfg, today)
        finally:
            con.close()
    inst: list[dict] = []
    if installed:
        try:
            inst = installed_apps(icons=icons)
        except Exception:  # noqa: BLE001 - never block Settings on a registry surprise
            inst = []
    return {"apps": {"recorded": pc, "installed": inst, "phone": phone}, "sites": sites, "busy": busy, "days": DAYS, "today": today.isoformat()}
