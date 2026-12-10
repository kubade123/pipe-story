"""Android companion source (docs/ANDROID_COMPANION.md §8).

The PC sync service writes what the phone uploads into the data folder:

    inbox/android/<device_id>/usage-YYYY-MM-DD.jsonl   (UTC date of the session start)

one JSON object per line:

    {"v": 1, "id": "<sha1>", "device_id": "android-<16 hex>", "package": "com.instagram.android",
     "label": "Instagram", "start_ms": 1764248400000, "end_ms": 1764249000000,
     "batch_id": "...", "received_ms": ...}

`ingest_android` turns the sessions of one story day into `bronze_window_segments` rows
with `source = "android"`, the phone's `device_id`, `app_key = package`, no window title
(never collected) and state `active`. Duplicates (retried uploads) are dropped by `id`;
the app denylist applies to package names, the title denylist to app labels (a match
drops the session). Labels are scrubbed and kept in `dim_android_app`, so package names
become app display names before anything reaches gold or the narrator."""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .. import pause
from ..config import Config
from ..db import insert_rows
from ..ingest import StepResult, id_base, now_utc
from ..patterns import app_matches, title_matches
from ..scrub import Scrubber

SOURCE = "android"
DEVICE_PREFIX = "android-"
# SQL predicates on a `device_id` column
PHONE_SQL = "device_id LIKE 'android-%'"
PC_SQL = "device_id NOT LIKE 'android-%'"
ID_OFFSET = 500_000  # android segment ids: yyyymmdd * 1e6 + 500000 + n (spool rows stay below)
MAX_SESSION = timedelta(hours=12)
MIN_SESSION = timedelta(seconds=5)
MAX_LABEL = 40

R_DEVICE = re.compile(r"^android-[0-9a-f]{16}$")
R_PACKAGE = re.compile(r"^[A-Za-z][\w]*(\.[A-Za-z0-9_]+)+$")

# Never characters of a story: the home screen, system UI, keyboards and PipeStory itself.
DROP_PACKAGES = [
    "com.android.systemui",
    "com.android.launcher*",
    "com.google.android.apps.nexuslauncher",
    "com.sec.android.app.launcher",
    "com.miui.home",
    "com.huawei.android.launcher",
    "com.oppo.launcher",
    "com.android.settings.intelligence",
    "com.google.android.inputmethod.*",
    "com.samsung.android.honeyboard",
    "com.android.permissioncontroller",
    "com.google.android.permissioncontroller",
    "app.pipestory.companion",
]

KNOWN_PACKAGES = {
    "com.instagram.android": "Instagram",
    "com.zhiliaoapp.musically": "TikTok",
    "com.ss.android.ugc.trill": "TikTok",
    "com.google.android.youtube": "YouTube",
    "com.whatsapp": "WhatsApp",
    "com.whatsapp.w4b": "WhatsApp Business",
    "org.telegram.messenger": "Telegram",
    "com.facebook.katana": "Facebook",
    "com.facebook.orca": "Messenger",
    "com.twitter.android": "X",
    "com.reddit.frontpage": "Reddit",
    "com.linkedin.android": "LinkedIn",
    "com.discord": "Discord",
    "com.slack": "Slack",
    "com.microsoft.teams": "Teams",
    "us.zoom.videomeetings": "Zoom",
    "com.google.android.gm": "Gmail",
    "com.microsoft.office.outlook": "Outlook",
    "com.android.chrome": "Chrome",
    "org.mozilla.firefox": "Firefox",
    "com.google.android.apps.maps": "Google Maps",
    "com.spotify.music": "Spotify",
    "com.netflix.mediaclient": "Netflix",
    "com.google.android.apps.photos": "Google Photos",
    "com.google.android.dialer": "Phone",
    "com.google.android.apps.messaging": "Messages",
    "com.android.settings": "Settings",
    "com.google.android.calendar": "Google Calendar",
    "com.google.android.keep": "Keep",
    "com.shopee.id": "Shopee",
    "com.tokopedia.tkpd": "Tokopedia",
    "com.gojek.app": "Gojek",
    "com.grabtaxi.passenger": "Grab",
    "com.duolingo": "Duolingo",
    "com.medium.reader": "Medium",
    "com.pinterest": "Pinterest",
    "com.amazon.kindle": "Kindle",
}

_labels: dict[str, str] = {}  # package (lower) -> scrubbed label, loaded from dim_android_app


def is_phone(device_id: str | None) -> bool:
    return bool(device_id) and device_id.startswith(DEVICE_PREFIX)


def is_package(app_key: str | None) -> bool:
    """`com.instagram.android` yes; `Code.exe`, `Microsoft.Photos.exe` no."""
    return bool(app_key) and not app_key.lower().endswith(".exe") and bool(R_PACKAGE.match(app_key))


def _humanize(package: str) -> str:
    skip = {"com", "org", "net", "app", "apps", "android", "mobile", "client", "google", "id", "co", "io", "main", "free", "lite"}
    parts = [p for p in package.split(".") if p.lower() not in skip and not p.isdigit()]
    name = parts[0] if parts else package.split(".")[-1]
    return name[:1].upper() + name[1:]


def display_name(package: str) -> str:
    """Package -> app name: built-in names first, then the phone's launcher label,
    else a readable piece of the package name."""
    low = package.lower()
    return KNOWN_PACKAGES.get(low) or _labels.get(low) or _humanize(package)


def load_labels(con) -> None:
    """Refresh the label cache from dim_android_app (each process: run, episode)."""
    try:
        rows = con.execute("SELECT package, label FROM dim_android_app").fetchall()
    except Exception:  # table missing on a read-only connection to an old file
        return
    _labels.clear()
    _labels.update({p.lower(): lb for p, lb in rows if p and lb})


def inbox(home: Path) -> Path:
    return home / "inbox" / "android"


def _ms(v) -> datetime:
    return datetime.fromtimestamp(int(v) / 1000.0, tz=timezone.utc).replace(tzinfo=None)


def read_events(home: Path, cfg: Config, d: date) -> tuple[list[dict], int, list[str]]:
    """Sessions overlapping story day d, deduped by id. -> (events, malformed, files)."""
    start, end = cfg.clock.bounds(d)
    root = inbox(home)
    if not root.is_dir():
        return [], 0, []
    days = {(start - timedelta(days=1)).date(), start.date(), end.date(), (end + timedelta(days=1)).date()}
    by_id: dict[str, dict] = {}
    bad = 0
    files = []
    for dev_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        for day in sorted(days):
            p = dev_dir / f"usage-{day.isoformat()}.jsonl"
            if not p.exists():
                continue
            files.append(f"{dev_dir.name}/{p.name}")
            with p.open("r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        r = json.loads(line)
                        dev = str(r["device_id"])
                        pkg = str(r["package"])
                        s, e = _ms(r["start_ms"]), _ms(r["end_ms"])
                        if not R_DEVICE.match(dev) or dev != dev_dir.name or not is_package(pkg) or e <= s or e - s > MAX_SESSION:
                            bad += 1
                            continue
                        eid = str(r.get("id") or f"{dev}|{pkg}|{r['start_ms']}")
                    except (ValueError, KeyError, TypeError, OSError, OverflowError):
                        bad += 1
                        continue
                    if e <= start or s >= end:
                        continue
                    by_id[eid] = {"id": eid, "device_id": dev, "package": pkg, "label": r.get("label"), "start": s, "end": e, "file": p.name}
    events = sorted(by_id.values(), key=lambda x: (x["device_id"], x["start"], x["end"], x["package"]))
    return events, bad, files


def clean_label(label, scrubber: Scrubber) -> str | None:
    if not isinstance(label, str):
        return None
    t = " ".join(label.split())[:MAX_LABEL].strip()
    if not t:
        return None
    return scrubber.scrub_text(t)


def ingest_android(con, cfg: Config, home: Path, scrubber: Scrubber, d: date) -> StepResult:
    """Phone sessions for story day d. Time inside a phone pause (0.16, pause_log.jsonl)
    is cut out: an older phone that does not know the pause still sends it."""
    events, bad, files = read_events(home, cfg, d)
    paused_wins = pause.windows(home, "phone")
    cut = 0
    if paused_wins:
        kept = []
        for ev in events:
            parts = pause.clip(ev["start"], ev["end"], paused_wins)
            if parts != [(ev["start"], ev["end"])]:
                cut += 1
            kept += [{**ev, "start": s, "end": e} for s, e in parts]
        events = kept
    out = []
    labels: dict[str, tuple[str, str]] = {}
    dropped = short = 0
    ts = now_utc()
    for ev in events:
        pkg, label = ev["package"], ev["label"]
        if app_matches(DROP_PACKAGES, pkg) or app_matches(cfg.denylist_apps, pkg) or (
            isinstance(label, str) and title_matches(cfg.denylist_title_patterns, label)
        ):
            dropped += 1
            continue
        if ev["end"] - ev["start"] < MIN_SESSION:
            short += 1
            continue
        lb = clean_label(label, scrubber)
        if lb:
            labels[pkg.lower()] = (pkg, lb, ev["device_id"])
        out.append(
            (id_base(d) + ID_OFFSET + len(out) + 1, ev["device_id"], SOURCE, ev["start"], ev["end"], pkg, None, "active", d, SOURCE, ev["file"], ts)
        )
    con.execute("BEGIN")
    con.execute("DELETE FROM bronze_window_segments WHERE story_date = ? AND source = ?", [d, SOURCE])
    if out:
        insert_rows(con, "bronze_window_segments", out)
    for _low, (pkg, lb, dev) in labels.items():
        con.execute("DELETE FROM dim_android_app WHERE lower(package) = lower(?)", [pkg])
        con.execute("INSERT INTO dim_android_app VALUES (?,?,?,?)", [pkg, lb, dev, d])
    con.execute("COMMIT")
    load_labels(con)
    if not files:
        return StepResult(0, 0, "no phone data (companion not paired or nothing synced for this day)")
    devices = len({e["device_id"] for e in events})
    return StepResult(
        len(events) + bad,
        len(out),
        f"devices={devices} files={len(files)} malformed={bad} denylisted={dropped} under_5s={short} paused_cut={cut}",
        extra={"devices": devices},
    )


def phone_summary(con, cfg: Config, d: date, late_start: datetime, day_end: datetime) -> dict | None:
    """The `phone` block of gold_daily_metrics (None when the phone saw nothing)."""
    rows = con.execute(
        f"SELECT device_id, app_key, start_utc, end_utc, duration_sec FROM silver_activity_timeline "
        f"WHERE story_date = ? AND {PHONE_SQL} AND state = 'active' ORDER BY start_utc",
        [d],
    ).fetchall()
    if not rows:
        return None
    per_app: dict[str, list[int]] = {}
    total = late = 0
    for _dev, app, s, e, dur in rows:
        a = per_app.setdefault(app, [0, 0])
        a[0] += dur
        a[1] += 1
        total += dur
        late += max(0, int((min(e, day_end) - max(s, late_start)).total_seconds()))
    # pickups: sessions that start more than 2 min after the previous one ended
    pickups, prev_end, longest, cur_s, cur_e = 0, None, 0, None, None
    for _dev, _app, s, e, _dur in rows:
        if prev_end is None or (s - prev_end).total_seconds() > 120:
            pickups += 1
            if cur_s is not None:
                longest = max(longest, int((cur_e - cur_s).total_seconds()))
            cur_s, cur_e = s, e
        else:
            cur_e = max(cur_e, e)
        prev_end = e if prev_end is None else max(prev_end, e)
    if cur_s is not None:
        longest = max(longest, int((cur_e - cur_s).total_seconds()))
    tz = cfg.clock.tz
    top = sorted(per_app.items(), key=lambda kv: (-kv[1][0], kv[0]))[:8]
    return {
        "devices": sorted({r[0] for r in rows}),
        "phone_sec": int(total),
        "sessions": len(rows),
        "pickups": pickups,
        "longest_pickup_sec": int(longest),
        "late_night_sec": int(late),
        "first_local": tz.to_local(rows[0][2]).strftime("%H:%M"),
        "last_local": tz.to_local(max(r[3] for r in rows)).strftime("%H:%M"),
        "top_apps": [{"app_key": a, "display_name": display_name(a), "active_sec": int(v[0]), "sessions": int(v[1])} for a, v in top],
    }


def event_id(device_id: str, package: str, start_ms: int) -> str:
    """Same id the phone computes: SHA-1 of `device|package|start_ms`."""
    import hashlib  # noqa: PLC0415

    return hashlib.sha1(f"{device_id}|{package}|{int(start_ms)}".encode()).hexdigest()


def write_events(home: Path, device_id: str, sessions: list[tuple[datetime, datetime, str, str | None]], batch_id: str = "sim") -> list[Path]:
    """Append sessions (naive UTC start, end, package, label) to the inbox exactly as the
    PC sync service does. Used by `pipestory simulate` and tests."""
    root = inbox(home) / device_id
    root.mkdir(parents=True, exist_ok=True)
    written: dict[Path, list[str]] = {}
    for s, e, pkg, label in sessions:
        sm = int(s.replace(tzinfo=timezone.utc).timestamp() * 1000)
        em = int(e.replace(tzinfo=timezone.utc).timestamp() * 1000)
        rec = {"v": 1, "id": event_id(device_id, pkg, sm), "device_id": device_id, "package": pkg, "label": label,
               "start_ms": sm, "end_ms": em, "batch_id": batch_id, "received_ms": em}
        written.setdefault(root / f"usage-{s.date().isoformat()}.jsonl", []).append(json.dumps(rec, ensure_ascii=False))
    for p, lines in written.items():
        with p.open("a", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
    return sorted(written)
