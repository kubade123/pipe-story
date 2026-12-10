"""\"Terakhir lo di sini\" (pick up where you left off): what the owner was doing in the
last ~60 minutes of the last active day, for a card at the top of Home.

Read-only, local, deterministic, no LLM: the rows are copied from pipeline data (the
scrubbed activity timeline, the Chrome history ingest, yesterday's episode `next_time`),
so every fact on the card is data the pipeline already validated. Denylists
(apps, title patterns, domains) are applied again here, so a denylist that grew since the
ingest still hides things. Pause and incognito never get this far: paused spans are
dropped at ingest and Chrome keeps no history for incognito.

Opening: URLs are opened by the app on click only. A file or folder gets a `path` only
when one can be resolved for certain: Windows "Recent items" shortcuts (.lnk targets)
matched by file name, and VS Code's recent workspaces matched by folder name. The path
must exist, and the match must be unique; otherwise the row has no `path` (no guessing).
"""

from __future__ import annotations

import json
import os
import re
import struct
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import lookback
from .config import Config, Paths
from .patterns import app_matches, domain_matches, title_matches
from .scrub import Scrubber
from .sources.android import PC_SQL
from .story import BROWSER_APPS, app_name, clean_title, files_in, project_in

WINDOW_MIN = 60
MAX_ITEMS = 5
MAX_SITES = 8
MAX_APPS = 5
MAX_AGE_DAYS = 14
REDACTED = "[redacted]"
# never offered as "Open": opening these would run them
RISKY_EXT = {
    "exe", "bat", "cmd", "com", "msi", "msp", "scr", "pif", "lnk", "url", "vbs", "vbe", "js", "jse", "wsf", "wsh", "ps1", "psm1",
    "reg", "jar", "hta", "cpl", "dll", "sys", "appx", "msix", "application", "gadget", "inf", "sh",
    "msc", "chm", "appref-ms", "settingcontent-ms", "scf", "iso", "img", "vhd", "vhdx", "xll", "ps1xml", "psd1", "mht", "mhtml", "website", "diagcab", "search-ms", "library-ms",
}  # fmt: skip
# apps that are the desktop itself, not something you "were in"
SKIP_APPS = {"explorer.exe", "searchhost.exe", "lockapp.exe", "shellexperiencehost.exe", "applicationframehost.exe", "startmenuexperiencehost.exe"}


# ------------------------------------------------------------ path lookup ---


def parse_lnk_target(data: bytes) -> str | None:
    """The local target path of a Windows .lnk shortcut ([MS-SHLLINK] LinkInfo), or None."""
    try:
        if len(data) < 76 or struct.unpack_from("<I", data, 0)[0] != 0x4C:
            return None
        flags = struct.unpack_from("<I", data, 20)[0]
        pos = 76
        if flags & 1:  # HasLinkTargetIDList
            pos += 2 + struct.unpack_from("<H", data, pos)[0]
        if not flags & 2:  # HasLinkInfo
            return None
        base = pos
        size, hsize, lflags, _vol, local_off, _net, suffix_off = struct.unpack_from("<IIIIIII", data, base)
        if not lflags & 1 or base + size > len(data):  # VolumeIDAndLocalBasePath
            return None

        def cstr(off: int, wide: bool) -> str:
            raw = data[base + off : base + size]
            if wide:
                end = next((i for i in range(0, len(raw) - 1, 2) if raw[i : i + 2] == b"\0\0"), len(raw))
                return raw[:end].decode("utf-16-le", "replace")
            return raw.split(b"\0", 1)[0].decode("cp1252", "replace")

        if hsize >= 0x24:
            uloc, usuf = struct.unpack_from("<II", data, base + 28)
            if uloc:
                return cstr(uloc, True) + (cstr(usuf, True) if usuf else "")
        return cstr(local_off, False) + (cstr(suffix_off, False) if suffix_off else "")
    except (struct.error, ValueError):
        return None


def _norm_path(p: str) -> str:
    return p.replace("/", "\\") if re.match(r"^[A-Za-z]:[\\/]", p) else p


def _recent_dir() -> Path | None:
    appdata = os.environ.get("APPDATA")
    return Path(appdata) / "Microsoft" / "Windows" / "Recent" if appdata else None


def recent_targets(folder: Path | None = None) -> list[str]:
    """Targets of the Windows Recent items shortcuts, newest first."""
    folder = folder or _recent_dir()
    if not folder or not folder.is_dir():
        return []
    try:
        links = sorted(folder.glob("*.lnk"), key=lambda p: p.stat().st_mtime, reverse=True)[:400]
    except OSError:
        return []
    out = []
    for p in links:
        try:
            t = parse_lnk_target(p.read_bytes()[:8192])
        except OSError:
            continue
        if t:
            out.append(_norm_path(t))
    return out


def vscode_folders(storage: list[Path] | None = None) -> list[str]:
    """Local folders VS Code (and Cursor) list as recent workspaces."""
    if storage is None:
        appdata = os.environ.get("APPDATA")
        storage = [Path(appdata) / n / "User" / "globalStorage" / "storage.json" for n in ("Code", "Code - Insiders", "Cursor")] if appdata else []
    uris: list[str] = []
    for f in storage:
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict):
            continue
        for e in (doc.get("openedPathsList") or {}).get("entries") or []:
            if isinstance(e, dict):
                uris.append(e.get("folderUri") or "")
        for fo in (doc.get("backupWorkspaces") or {}).get("folders") or []:
            if isinstance(fo, dict):
                uris.append(fo.get("folderUri") or "")
        for w in (doc.get("profileAssociations") or {}).get("workspaces") or {}:
            uris.append(w if isinstance(w, str) else "")
    out = []
    for u in uris:
        if not u.startswith("file:///"):
            continue  # remote, WSL, SSH: not a plain local path
        p = unquote(urlsplit(u).path)
        if re.match(r"^/[A-Za-z]:", p):
            p = p[1:]
        p = _norm_path(p)
        if p not in out:
            out.append(p)
    return out


class Lookup:
    """Name -> a path that is certainly the one meant (exactly one existing candidate)."""

    def __init__(self, recent: list[str] | None = None, folders: list[str] | None = None, exists=os.path.exists):
        self.recent = recent or []
        self.folders = folders or []
        self.exists = exists

    @staticmethod
    def _base(p: str) -> str:
        return re.split(r"[\\/]", p.rstrip("\\/"))[-1].lower()

    def _unique(self, name: str, paths: list[str]) -> str | None:
        found: list[str] = []
        for p in paths:
            if self._base(p) == name.lower() and p.lower() not in (x.lower() for x in found) and self.exists(p):
                found.append(p)
        return found[0] if len(found) == 1 else None

    def file(self, name: str) -> str | None:
        if name.rsplit(".", 1)[-1].lower() in RISKY_EXT:
            return None
        return self._unique(name, self.recent)

    def project(self, name: str) -> str | None:
        return self._unique(name, self.folders + [p for p in self.recent if "." not in self._base(p)])


def default_lookup() -> Lookup:
    return Lookup(recent_targets(), vscode_folders())


# ----------------------------------------------------------------- picking --


def _denied_title(cfg: Config, title: str | None) -> bool:
    return not title or title == REDACTED or title_matches(cfg.denylist_title_patterns, title)


def pick_items(segs: list[tuple], cfg: Config, lookup: Lookup | None = None) -> list[dict]:
    """The last 3-5 projects/files in the window, newest first, one row each."""
    items: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(kind: str, name: str, app: str) -> None:
        key = (kind, name.lower())
        if key in seen or len(items) >= MAX_ITEMS:
            return
        seen.add(key)
        row = {"kind": kind, "name": name, "app": app_name(app)}
        path = (lookup.project(name) if kind == "project" else lookup.file(name)) if lookup else None
        if path:
            row["path"] = path
        items.append(row)

    for _s, _e, app, title, _state in sorted(segs, key=lambda r: r[1], reverse=True):
        if app_matches(cfg.denylist_apps, app) or _denied_title(cfg, title):
            continue
        proj = project_in(title)
        if proj:
            add("project", proj, app)
        if (app or "").lower() in BROWSER_APPS:
            continue
        for f in files_in(title):
            add("file", f, app)
    return items


def pick_sites(visits: list[tuple], cfg: Config) -> list[dict]:
    """The last Chrome pages, newest first, one per address, at most 8."""
    scrub = Scrubber(cfg.internal_hostnames)
    out: list[dict] = []
    seen: set[str] = set()
    for _utc, url, domain, title in sorted(visits, key=lambda r: r[0], reverse=True):
        if not url or not domain or domain_matches(cfg.denylist_domains, domain):
            continue
        if title and title_matches(cfg.denylist_title_patterns, title):
            continue
        # internal hosts, IPs and ID-like path segments (private docs) never show
        if scrub.scrub_url(url) != url or scrub.scrub_host(domain) != domain:
            continue
        key = url.lower().rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        label = clean_title(scrub.scrub_text(title)) if title else ""
        out.append({"domain": domain, "title": label if label and label != REDACTED else "", "url": url})
        if len(out) >= MAX_SITES:
            break
    return out


def pick_apps(segs: list[tuple], cfg: Config) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for _s, _e, app, _t, _state in sorted(segs, key=lambda r: r[1], reverse=True):
        k = (app or "").lower()
        if not k or k in seen or k in SKIP_APPS or app_matches(cfg.denylist_apps, app):
            continue
        seen.add(k)
        out.append({"key": app, "name": app_name(app)})
        if len(out) >= MAX_APPS:
            break
    return out


def pick(segs: list[tuple], visits: list[tuple], cfg: Config, lookup: Lookup | None = None, next_time: str | None = None) -> dict:
    """Rows for the card from the window's segments (start, end, app, title, state)
    and Chrome visits (utc, url, domain, title). Both already cut to the window."""
    active = [s for s in segs if s[4] == "active"]
    return {
        "items": pick_items(active, cfg, lookup),
        "sites": pick_sites(visits, cfg),
        "apps": pick_apps(active, cfg),
        "next_time": next_time or None,
    }


def last_window(con, today: date, minutes: int = WINDOW_MIN) -> tuple[date, datetime, datetime] | None:
    """(last active story day before today, window start, window end) in UTC."""
    row = con.execute(
        f"SELECT story_date, max(end_utc) FROM silver_activity_timeline WHERE state = 'active' AND {PC_SQL} AND story_date < ? "
        "AND story_date >= ? GROUP BY story_date ORDER BY story_date DESC LIMIT 1",
        [today, today - timedelta(days=MAX_AGE_DAYS)],
    ).fetchone()
    if not row:
        return None
    return row[0], row[1] - timedelta(minutes=minutes), row[1]


def next_time_line(home: Path, day: date) -> str | None:
    for e in lookback.episodes(home):
        if e.get("story_date") == day.isoformat():
            nt = e.get("next_time") or {}
            line = (nt.get("heading") or "").strip() if isinstance(nt, dict) else ""
            return line or None
    return None


def build(home: Path, today: date | None = None, lookup: Lookup | None = None) -> dict:
    """The card: {"show": bool, "date", "ended": "HH:MM", items, sites, apps, next_time}."""
    from . import db

    cfg = Config.load(home)
    today = today or cfg.clock.today()
    dbp = Paths(home).db
    if not dbp.exists():
        return {"show": False, "today": today.isoformat()}
    con = db.connect(dbp, read_only=True)
    try:
        win = last_window(con, today)
        if not win:
            return {"show": False, "today": today.isoformat()}
        day, start, end = win
        segs = con.execute(
            f"SELECT start_utc, end_utc, app_key, title_scrubbed, state FROM silver_activity_timeline WHERE story_date = ? AND {PC_SQL} "
            "AND end_utc > ? AND start_utc < ?",
            [day, start, end],
        ).fetchall()
        visits = con.execute(
            "SELECT visit_utc, url, domain, page_title FROM bronze_chrome_visits WHERE story_date = ? AND visit_utc >= ? AND visit_utc <= ?",
            [day, start, end],
        ).fetchall()
    finally:
        con.close()
    card = pick(segs, visits, cfg, lookup if lookup is not None else default_lookup(), next_time_line(home, day))
    card |= {"date": day.isoformat(), "today": today.isoformat(), "ended": cfg.clock.tz.to_local(end).strftime("%H:%M")}
    card["show"] = bool(card["items"] or card["sites"] or card["apps"] or card["next_time"])
    return card
