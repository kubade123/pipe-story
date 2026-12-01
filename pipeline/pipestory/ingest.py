"""Bronze ingest: collector spool -> bronze_window_segments, Chrome History ->
bronze_chrome_visits. Denylists are applied here too (data never stored)."""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from . import pause
from .config import Config
from .db import insert_rows
from .patterns import app_matches, domain_matches, title_matches
from .timeutil import parse_utc, utc_to_webkit, webkit_to_utc

VALID_STATES = {"active", "idle", "passive", "locked", "paused"}
REDACTED = "[redacted]"


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def id_base(d: date) -> int:
    """Deterministic, day-unique ids: yyyymmdd * 1e6 + n."""
    return int(d.strftime("%Y%m%d")) * 1_000_000


@dataclass
class StepResult:
    rows_in: int = 0
    rows_out: int = 0
    message: str = ""
    status: str = "ok"
    extra: dict = field(default_factory=dict)


# ---------------------------------------------------------------- spool ----


def read_spool(spool_dir: Path, d: date) -> tuple[list[dict], int, list[str]]:
    """Rows for story day d. Returns (rows, malformed_lines, files_read)."""
    rows: list[dict] = []
    bad = 0
    files = []
    p = spool_dir / f"{d.isoformat()}.jsonl"
    if p.exists():
        files.append(p.name)
        with p.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                    if r.get("story_date") != d.isoformat():
                        continue
                    r["_start"] = parse_utc(r["start_utc"])
                    r["_end"] = parse_utc(r["end_utc"])
                    if r.get("state") not in VALID_STATES or r["_end"] <= r["_start"]:
                        bad += 1
                        continue
                    r["_file"] = p.name
                    rows.append(r)
                except (ValueError, KeyError, TypeError):
                    bad += 1
    return rows, bad, files


def ingest_spool(con, cfg: Config, spool_dir: Path, d: date) -> StepResult:
    rows, bad, files = read_spool(spool_dir, d)
    dropped = 0
    out = []
    rows.sort(key=lambda r: (r.get("device_id") or "", r["_start"], r["_end"]))
    ts = now_utc()
    for r in rows:
        app = r.get("app_key")
        if app and app_matches(cfg.denylist_apps, app):
            dropped += 1
            continue
        title = r.get("window_title")
        if title and title != REDACTED and title_matches(cfg.denylist_title_patterns, title):
            title = REDACTED
        out.append(
            (
                id_base(d) + len(out) + 1,
                r.get("device_id") or "unknown",
                r.get("source") or "windows",
                r["_start"],
                r["_end"],
                app,
                title,
                r["state"],
                d,
                r.get("end_reason"),
                r["_file"],
                ts,
            )
        )
    con.execute("BEGIN")
    con.execute("DELETE FROM bronze_window_segments WHERE story_date = ?", [d])
    if out:
        insert_rows(con, "bronze_window_segments", out)
    con.execute("COMMIT")
    msg = f"files={','.join(files) or 'none'} malformed={bad} denylisted={dropped}"
    status = "ok" if files else "warn"
    if not files:
        msg = f"no spool file for {d} in {spool_dir}"
    return StepResult(len(rows) + bad, len(out), msg, status)


# --------------------------------------------------------------- chrome ----


def find_profiles(user_data: Path) -> list[tuple[str, str]]:
    """(profile_dir, display_name) for every profile listed in Local State,
    plus any Default / Profile N folder with a History file."""
    found: dict[str, str] = {}
    ls = user_data / "Local State"
    if ls.exists():
        try:
            info = json.loads(ls.read_text(encoding="utf-8", errors="replace"))
            for k, v in (info.get("profile", {}).get("info_cache", {}) or {}).items():
                found[k] = (v or {}).get("name") or k
        except (ValueError, AttributeError):
            pass
    if user_data.exists():
        for p in sorted(user_data.iterdir()):
            if p.is_dir() and (p.name == "Default" or p.name.startswith("Profile ")) and (p / "History").exists():
                found.setdefault(p.name, p.name)
    return sorted(found.items())


def clean_url(url: str) -> tuple[str | None, str | None]:
    """Drop query and fragment (never stored). Returns (url, domain) or
    (None, None) for non-web schemes."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None, None
    if parts.scheme.lower() not in ("http", "https"):
        return None, None
    host = (parts.hostname or "").lower()
    if not host:
        return None, None
    netloc = host + (f":{parts.port}" if parts.port else "")
    domain = host[4:] if host.startswith("www.") else host
    return urlunsplit((parts.scheme.lower(), netloc, parts.path, "", "")), domain


SUBFRAME_TYPES = {3, 4}  # AUTO_SUBFRAME, MANUAL_SUBFRAME: not pages the user saw


def read_history_copy(history: Path, start_utc: datetime, end_utc: datetime) -> list[tuple]:
    """Copy History (+ journal) to a temp dir and read the copy. The live DB is
    never opened."""
    tmp = Path(tempfile.mkdtemp(prefix="pipestory-chrome-"))
    try:
        dst = tmp / "History"
        shutil.copyfile(history, dst)
        journal = history.with_name("History-journal")
        if journal.exists():
            try:
                shutil.copyfile(journal, tmp / "History-journal")
            except OSError:
                pass
        q = (
            "SELECT v.id, v.visit_time, v.visit_duration, v.transition, u.url, u.title "
            "FROM visits v JOIN urls u ON u.id = v.url WHERE v.visit_time >= ? AND v.visit_time < ? ORDER BY v.visit_time"
        )
        args = (utc_to_webkit(start_utc), utc_to_webkit(end_utc))
        try:
            con = sqlite3.connect(f"{dst.as_uri()}?mode=ro", uri=True)
            try:
                return con.execute(q, args).fetchall()
            finally:
                con.close()
        except sqlite3.DatabaseError:
            # A hot journal needs a rollback, which read-only mode cannot do.
            # This is our private copy, so open it read-write to recover.
            con = sqlite3.connect(str(dst))
            try:
                return con.execute(q, args).fetchall()
            finally:
                con.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def pc_paused_windows(con, home: Path | None, d: date) -> list[pause.Window]:
    """When the PC was paused around story day d: the collector's `paused` segments (run
    ingest_spool first), the pause log and a pause that is on right now."""
    rows = con.execute(
        "SELECT start_utc, end_utc FROM bronze_window_segments WHERE story_date = ? AND state = 'paused' AND source <> 'android'", [d]
    ).fetchall()
    extra = [(r[0], r[1]) for r in rows]
    if home is not None:
        last = con.execute(
            "SELECT max(end_utc) FROM bronze_window_segments WHERE story_date = ? AND state <> 'paused' AND source <> 'android'", [d]
        ).fetchone()[0]
        w = pause.pause_file_window(home, last, now_utc())
        if w:
            extra.append(w)
    return pause.windows(home, "pc", extra)


def ingest_chrome(con, cfg: Config, user_data: Path, device_id: str, d: date, home: Path | None = None) -> StepResult:
    """Chrome History for story day d. Visits while the PC was paused (0.16) are dropped
    here, so they never reach bronze, Stats or an episode."""
    clock = cfg.clock
    start, end = clock.bounds(d)
    paused_wins = pc_paused_windows(con, home, d)
    paused = 0
    profiles = find_profiles(user_data)
    out = []
    errors = []
    denied = 0
    skipped = 0
    rows_in = 0
    ts = now_utc()
    for pdir, pname in profiles:
        hist = user_data / pdir / "History"
        if not hist.exists():
            continue
        try:
            rows = read_history_copy(hist, start, end)
        except (OSError, sqlite3.Error) as e:
            errors.append(f"{pdir}: {type(e).__name__}")
            continue
        rows_in += len(rows)
        for vid, vtime, vdur, trans, url, title in rows:
            if (int(trans or 0) & 0xFF) in SUBFRAME_TYPES:
                skipped += 1
                continue
            curl, domain = clean_url(url or "")
            if curl is None:
                skipped += 1
                continue
            if domain_matches(cfg.denylist_domains, domain):
                denied += 1
                continue
            vutc = webkit_to_utc(vtime)
            if paused_wins and pause.inside(vutc, paused_wins):
                paused += 1
                continue
            out.append([device_id, "chrome", pname, int(vid), vutc, curl, domain, title or None, (vdur or 0) / 1e6, int(trans or 0) & 0xFF])
    out.sort(key=lambda r: (r[4], r[2], r[3]))
    rows = [(id_base(d) + i + 1, *r, d, "History", ts) for i, r in enumerate(out)]
    con.execute("BEGIN")
    con.execute("DELETE FROM bronze_chrome_visits WHERE story_date = ?", [d])
    if rows:
        insert_rows(con, "bronze_chrome_visits", rows)
    con.execute("COMMIT")
    if not profiles:
        return StepResult(0, 0, f"no Chrome profiles found under {user_data}", "skipped")
    msg = f"profiles={len(profiles)} denylisted={denied} skipped_non_page={skipped} paused={paused}"
    if errors:
        msg += " errors=" + ";".join(errors)
    return StepResult(rows_in, len(rows), msg, "warn" if errors else "ok", {"profiles": len(profiles)})
