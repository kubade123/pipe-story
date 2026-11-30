"""Generated snapshot cards (M3, PRD §5.3 fallback): one "polaroid" per story
beat, drawn by the app from facts only: app icons, Chrome's local favicons and
the beat's receipts. M5 puts real (opt-in) screenshots in the same place; a card
is used whenever there is no safe screenshot.

Stored in `gold_story_photos` (shot_id NULL = generated card) and in the
episode JSON (`photos`). Icons are embedded as data URIs; nothing here is ever
sent to an LLM.

App icons: the collector records each app's executable path in `apps.json`;
on Windows the icon is extracted once (images.exe_icon_png) and cached in
`icons/apps/`. Favicons: Chrome's own `Favicons` database (a copy, read only),
for the scrubbed hosts of the beat."""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import tempfile
from datetime import date
from pathlib import Path

from . import i18n
from .config import Config, Paths, chrome_user_data_dir
from .images import data_uri, exe_icon_png, is_png
from .ingest import find_profiles, now_utc
from .story import app_name

MAX_ICON_BYTES = 12_000


def _safe(name: str) -> str:
    return re.sub(r"[^a-z0-9._-]", "_", name.lower())[:80]


class Icons:
    """App icons (by app key or display name) and favicons (by host), memoized."""

    def __init__(self, paths: Paths, con, d: date, chrome_dir: Path | None = None):
        self.paths = paths
        self.cache_dir = paths.home / "icons" / "apps"
        keys = [r[0] for r in con.execute("SELECT DISTINCT app_key FROM silver_activity_timeline WHERE story_date = ? AND app_key IS NOT NULL", [d]).fetchall()]
        self.key_by_name = {app_name(k).lower(): k for k in keys}
        try:
            self.exe_paths = json.loads((paths.home / "apps.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.exe_paths = {}
        self.chrome_dir = chrome_dir or chrome_user_data_dir()
        self._fav: dict[str, str | None] | None = None
        self._app: dict[str, str | None] = {}

    def app_key(self, name: str) -> str | None:
        return self.key_by_name.get((name or "").lower())

    def app(self, name_or_key: str) -> str | None:
        key = self.app_key(name_or_key) or name_or_key
        if key in self._app:
            return self._app[key]
        uri = None
        cached = self.cache_dir / f"{_safe(key)}.png"
        if cached.exists():
            b = cached.read_bytes()
            uri = data_uri(b) if is_png(b) and len(b) <= MAX_ICON_BYTES else None
        else:
            exe = next((v for k, v in self.exe_paths.items() if k.lower() == key.lower()), None)
            png = exe_icon_png(exe) if exe else None
            if png and len(png) <= MAX_ICON_BYTES:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                cached.write_bytes(png)
                uri = data_uri(png)
        self._app[key] = uri
        return uri

    def favicon(self, host: str) -> str | None:
        if self._fav is None:
            self._fav = {}
        if host in self._fav:
            return self._fav[host]
        self._fav[host] = None
        if not re.match(r"^[a-z0-9.-]+$", host or ""):
            return None  # scrubbed placeholders like [ip]
        for prof, _ in find_profiles(self.chrome_dir) if self.chrome_dir.exists() else []:
            db = self.chrome_dir / prof / "Favicons"
            if not db.exists():
                continue
            png = _read_favicon(db, host)
            if png:
                self._fav[host] = data_uri(png)
                break
        return self._fav[host]


def _read_favicon(db: Path, host: str) -> bytes | None:
    tmp = Path(tempfile.mkdtemp(prefix="pipestory-fav-"))
    try:
        dst = tmp / "Favicons"
        shutil.copyfile(db, dst)
        con = sqlite3.connect(f"{dst.as_uri()}?mode=ro", uri=True)
        try:
            rows = con.execute(
                "SELECT b.image_data, b.width FROM icon_mapping m JOIN favicon_bitmaps b ON b.icon_id = m.icon_id "
                "WHERE m.page_url LIKE ? OR m.page_url LIKE ? OR m.page_url LIKE ? OR m.page_url LIKE ? "
                "ORDER BY abs(b.width - 32), b.last_updated DESC LIMIT 5",
                [f"https://{host}/%", f"http://{host}/%", f"https://www.{host}/%", f"http://www.{host}/%"],
            ).fetchall()
        finally:
            con.close()
        for data, _w in rows:
            b = bytes(data or b"")
            if is_png(b) and len(b) <= MAX_ICON_BYTES:
                return b
    except (OSError, sqlite3.Error):
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return None


def _line(label: str, icon: str | None = None, value: str | None = None) -> dict:
    return {"label": label, "icon": icon, "value": value}


def card_for(beat: dict, icons: Icons, lang: str = "en") -> dict | None:
    """The generated card for one beat; None when the beat has nothing to show.
    Words in the story language (`story.cards` of its translation file)."""
    T = i18n.translator(lang)
    dur = lambda v: i18n.short_duration(v, lang) if v else v  # noqa: E731
    r, t = beat["receipts"], beat["type"]
    base = {"beat_id": beat["beat_id"], "kind": "", "source": "card", "time": beat["start"]}
    if t == "spiral" and r.get("pages"):
        sites = r.get("top_sites") or []
        return base | {
            "kind": "tabs",
            "big": T("story.cards.pages_big", pages=r["pages"]),
            "lines": [_line(h, icons.favicon(h)) for h in sites[:4]],
            "caption": T("story.cards.pages_caption", pages=r["pages"], sites=r.get("sites", len(sites))),
        }
    if t == "spiral":
        apps = beat.get("apps") or []
        return base | {
            "kind": "switch",
            "big": f"⇄ {r.get('app_switches', 0)}",
            "lines": [_line(a, icons.app(a)) for a in apps[:4]],
            "caption": T("story.cards.switches_caption", n=r.get("app_switches", 0)),
        }
    if t == "interlude":
        last = r.get("last_app_before")
        return base | {
            "kind": "away",
            "big": T("story.cards.away_big"),
            "lines": [_line(T("story.cards.last_seen", app=last), icons.app(last) if last else None) | {"app": last}] if last else [],
            "caption": T("story.cards.away_caption", duration=dur(r.get("duration", ""))).strip(),
        }
    if t == "breakthrough" and r.get("new_file"):
        app = r.get("app")
        return base | {
            "kind": "file",
            "big": r["new_file"],
            "lines": [_line(app, icons.app(app) if app else None, dur(r.get("time_on_file")))] if app else [],
            "caption": T("story.cards.new_file", file=r["new_file"])[:60],
        }
    if t == "post_credits":
        return base | {
            "kind": "moon",
            "big": dur(r.get("after_23_time", "")),
            "lines": [_line(T("story.cards.last_activity", time=r.get("last_activity", "")))],
            "caption": T("story.cards.late_caption", time=dur(r.get("after_23_time", ""))),
        }
    if t in ("setup", "turn", "breakthrough"):
        primary = r.get("primary_app") or (beat.get("apps") or [None])[0]
        active = dur(r.get("active") or r.get("peak_arc_active") or r.get("duration", ""))
        apps = beat.get("apps") or ([primary] if primary else [])
        return base | {
            "kind": "focus",
            "big": active,
            "lines": [_line(a, icons.app(a)) for a in apps[:3]],
            "caption": T("story.cards.focus_caption", active=active, app=primary) if primary else active,
            "app": icons.app_key(primary) if primary else None,
        }
    return None


def build_cards(con, cfg: Config, paths: Paths, d: date, beats: list[dict], chrome_dir: Path | None = None, lang: str = "en") -> list[dict]:
    """Cards for the day's beats, written to gold_story_photos (replacing D's
    generated cards; M5 screenshots are kept)."""
    icons = Icons(paths, con, d, chrome_dir)
    cards = [c for c in (card_for(b, icons, lang) for b in beats) if c]
    con.execute("DELETE FROM gold_story_photos WHERE story_date = ? AND shot_id IS NULL", [d])
    for c in cards:
        con.execute(
            "INSERT INTO gold_story_photos (story_date, beat_id, shot_id, source, caption, image_path, card_json, chosen_at) VALUES (?,?,?,?,?,?,?,?)",
            [d, c["beat_id"], None, "card", c["caption"], None, json.dumps(c), now_utc()],
        )
    return cards
