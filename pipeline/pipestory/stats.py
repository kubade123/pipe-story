"""Stats page (0.11): Today / Week / Month screen time, PC + phone, told as a short
story about the owner's own day.

`pipestory stats show --period day|week|month --date D` answers one JSON object for the
app (app/src/lib/stats/): headline numbers against the owner's own usual (a rolling
baseline), hourly or daily bars (PC vs phone), top apps, categories, top websites
(scrubbed domains), Morning / Afternoon / Night chapters, chart callouts and a written
paragraph. `pipestory stats app --name N --date D` answers one app's small history.

Facts come only from data PipeStory already has: the cleaned timeline
(silver_activity_timeline: desktop app sessions and synced phone sessions) and the Chrome
tab attribution (scrubbed domains). Days not built yet (today, or yesterday before the
morning run) are built on the fly in a throwaway in-memory database with the same ingest
steps, so the denylists and the scrubber apply exactly as in the morning run; nothing is
written to the journal database. Such a day is built once and its scrubbed rows kept in
cache/stats-live/ until its inputs change (live_rows). Ignored apps and sites are also
dropped at query time (settings changed after a day was built).

Speed (0.11.1): one read-only connection per answer, set-based queries (the baseline and
every top app's usual in one query each, an app's history reads only that app's rows),
names and categories matched once per app / domain, the hours cut once.
tools/stats_bench.py times it on ~90 simulated days.

The paragraph is deterministic: templates in the story language (locales
`story.stats.*`), flavoured by the day's storyteller (Roast, Coach, Noir; souls get the
Coach flavour), Indonesian in the episode's register (aku/kamu or gue/lo, the same
`to_gue_lo` and checker as the template episodes). No LLM call, nothing leaves the PC.
If an episode of the day exists in the same language, its opening line is reused."""

from __future__ import annotations

import json
import os
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from . import i18n
from .config import Config, Paths
from .patterns import app_matches, domain_matches
from .sources import android

PERIODS = ("day", "week", "month")
SESSION_GAP = 60  # s: the same app again within a minute is the same session
FOCUS_GAP = timedelta(minutes=10)  # like silver_focus_arcs
FOCUS_BLOCK = 25 * 60  # a run of PC work this long counts as focus
STREAK_BLOCK = 45 * 60  # a day "with a deep focus block"
BASELINE_DAYS = {"day": 28, "week": 28, "month": 90}
MIN_BASELINE = 3
LIVE_DAYS = 2  # unbuilt days up to this far back are built on the fly
VOICES = ("roast", "coach", "noir")
CHAPTERS = (("morning", 0, 12), ("afternoon", 12, 18), ("night", 18, 28))  # local hours, night runs past midnight
SCROLL = {"social", "video"}

# Built-in categories when pipestory.toml has none for an app or site ([app_categories],
# [domain_categories] win). Keys are lower-case exe names, packages or domains.
APP_CATS = {
    "code": ["code.exe", "code - insiders.exe", "cursor.exe", "devenv.exe", "pycharm64.exe", "idea64.exe", "rider64.exe", "sublime_text.exe",
             "notepad++.exe", "windowsterminal.exe", "wt.exe", "powershell.exe", "pwsh.exe", "cmd.exe", "dbeaver.exe", "datagrip64.exe",
             "github desktop.exe", "postman.exe", "docker desktop.exe"],
    "browser": ["chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "com.android.chrome", "org.mozilla.firefox"],
    "chat": ["slack.exe", "ms-teams.exe", "teams.exe", "discord.exe", "telegram.exe", "whatsapp.exe", "zoom.exe", "com.whatsapp", "com.whatsapp.w4b",
             "org.telegram.messenger", "com.facebook.orca", "com.discord", "com.slack", "com.microsoft.teams", "us.zoom.videomeetings", "jp.naver.line.android"],
    "social": ["com.instagram.android", "com.zhiliaoapp.musically", "com.ss.android.ugc.trill", "com.facebook.katana", "com.twitter.android",
               "com.reddit.frontpage", "com.linkedin.android", "com.pinterest", "com.snapchat.android", "com.instagram.barcelona"],
    "video": ["com.google.android.youtube", "com.netflix.mediaclient", "vlc.exe", "com.disney.disneyplus", "tv.twitch.android.app"],
    "music": ["spotify.exe", "com.spotify.music", "com.google.android.apps.youtube.music"],
    "office": ["winword.exe", "excel.exe", "powerpnt.exe", "outlook.exe", "olk.exe", "onenote.exe", "obsidian.exe", "notion.exe", "notepad.exe",
               "com.google.android.gm", "com.microsoft.office.outlook", "com.google.android.apps.docs", "md.obsidian"],
    "games": ["steam.exe", "steamwebhelper.exe", "epicgameslauncher.exe"],
    "files": ["explorer.exe"],
}
DOMAIN_CATS = {
    "social": ["reddit.com", "*.reddit.com", "x.com", "twitter.com", "instagram.com", "*.instagram.com", "facebook.com", "*.facebook.com",
               "tiktok.com", "*.tiktok.com", "news.ycombinator.com", "linkedin.com", "*.linkedin.com", "threads.net"],
    "video": ["youtube.com", "*.youtube.com", "netflix.com", "*.netflix.com", "twitch.tv", "*.twitch.tv", "vimeo.com"],
    "music": ["open.spotify.com", "music.youtube.com", "soundcloud.com"],
    "reading": ["wikipedia.org", "*.wikipedia.org", "medium.com", "*.medium.com", "substack.com", "*.substack.com"],
    "chat": ["mail.google.com", "outlook.live.com", "outlook.office.com", "web.whatsapp.com", "web.telegram.org", "app.slack.com", "discord.com"],
    "office": ["docs.google.com", "drive.google.com", "notion.so", "*.notion.so", "calendar.google.com"],
}
_APP_CAT = {k: c for c, ks in APP_CATS.items() for k in ks}


@dataclass(slots=True)
class Seg:
    day: date
    device: str
    app: str
    state: str
    start: datetime
    end: datetime
    sec: int
    domain: str | None
    phone: bool = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self.phone = android.is_phone(self.device)


# ----------------------------------------------------------------- periods --


def period_bounds(kind: str, d: date) -> tuple[date, date]:
    """First and last story day of the day / ISO week (Monday first) / calendar month holding d."""
    if kind == "day":
        return d, d
    if kind == "week":
        a = d - timedelta(days=d.weekday())
        return a, a + timedelta(days=6)
    if kind == "month":
        a = d.replace(day=1)
        nxt = (a.replace(year=a.year + 1, month=1) if a.month == 12 else a.replace(month=a.month + 1))
        return a, nxt - timedelta(days=1)
    raise ValueError(f"period must be one of {', '.join(PERIODS)}")


def shift(kind: str, d: date, step: int) -> date:
    """The same kind of period, `step` periods earlier (-1) or later (+1)."""
    if kind == "day":
        return d + timedelta(days=step)
    if kind == "week":
        return period_bounds("week", d)[0] + timedelta(days=7 * step)
    a = period_bounds("month", d)[0]
    m = a.month - 1 + step
    return a.replace(year=a.year + m // 12, month=m % 12 + 1)


def _days(a: date, b: date) -> list[date]:
    return [a + timedelta(days=i) for i in range((b - a).days + 1)]


# ------------------------------------------------------------------ reading --


SEG_SQL = """
    SELECT t.story_date, t.device_id, t.app_key, t.state, t.start_utc, t.end_utc, t.duration_sec, a.domain
    FROM silver_activity_timeline t
    LEFT JOIN silver_tab_attribution a ON a.segment_id = t.segment_id AND a.story_date = t.story_date
    WHERE t.story_date BETWEEN ? AND ? AND t.app_key IS NOT NULL AND t.duration_sec > 0
      AND (t.state = 'active' OR (t.state = 'passive' AND t.device_id NOT LIKE 'android-%')){keys}
    ORDER BY t.device_id, t.start_utc"""


def _seg_sql(keys: list[str] | None = None) -> str:
    return SEG_SQL.format(keys=f" AND t.app_key IN ({','.join('?' * len(keys))})" if keys else "")


def _open(home: Path):
    """The journal database read-only, or (None, busy) when missing or held by a build.
    Opened once per answer: opening the file costs ~40 ms (its catalog is read)."""
    p = Paths(home).db
    if not p.exists():
        return None, False
    try:
        import duckdb  # noqa: PLC0415

        return duckdb.connect(str(p), read_only=True), False
    except Exception:  # noqa: BLE001 - a running build holds the file
        return None, True


def _built(con, a: date, b: date) -> set[date]:
    if con is None:
        return set()
    return {r[0] for r in con.execute("SELECT story_date FROM gold_daily_metrics WHERE story_date BETWEEN ? AND ?", [a, b]).fetchall()}


def _cats(con) -> tuple[dict, dict]:
    if con is None:
        return {}, {}
    apps = {k.lower(): c for k, c in con.execute("SELECT app_key, category FROM dim_app WHERE category IS NOT NULL").fetchall()}
    doms = {k.lower(): c for k, c in con.execute("SELECT domain, category FROM dim_domain WHERE category IS NOT NULL").fetchall()}
    return apps, doms


def _device(home: Path) -> str:
    from .run import device_id  # noqa: PLC0415

    paths = Paths(home)
    try:
        return paths.device_id_file.read_text(encoding="utf-8").strip() or device_id(paths)
    except OSError:
        return "win-local"


def live_con(home: Path, cfg: Config, days: list[date]):
    """The given unbuilt days in a throwaway in-memory database, built with the morning
    run's own ingest and silver steps (denylists, scrubber), nothing written to disk."""
    import duckdb  # noqa: PLC0415

    from . import db, ingest, model  # noqa: PLC0415
    from .config import chrome_user_data_dir  # noqa: PLC0415
    from .scrub import Scrubber  # noqa: PLC0415

    con = duckdb.connect(":memory:")
    for stmt in db.SCHEMA:
        con.execute(stmt)
    paths = Paths(home)
    scrub = Scrubber(cfg.internal_hostnames)
    dev = _device(home)
    chrome = chrome_user_data_dir()
    for d in days:
        ingest.ingest_spool(con, cfg, paths.spool, d)
        try:
            ingest.ingest_chrome(con, cfg, chrome, dev, d, home)
        except Exception:  # noqa: BLE001 - Chrome missing or busy: apps only
            pass
        try:
            android.ingest_android(con, cfg, home, scrub, d)
        except Exception:  # noqa: BLE001
            pass
    model.build_dims(con, cfg, dev)
    for d in days:
        model.build_timeline(con, cfg, scrub, d)
        model.build_tab_attribution(con, cfg, scrub, d)
    return con


# A live day is built once and kept in cache/stats-live/<day>.json (scrubbed rows, like
# the journal holds for built days) until one of its inputs changes: the spool file, a
# Chrome History, the phone inbox, pipestory.toml (denylists), the device, the zone or
# a pause (0.16).
# Today, Week, Month and an app's history opened one after another build today once.
LIVE_CACHE_VERSION = 1
LIVE_CACHE_MAX_AGE = 600  # s: rebuilt after this anyway


def _stat(p: Path) -> list[int] | None:
    try:
        st = p.stat()
    except OSError:
        return None
    return [st.st_size, st.st_mtime_ns]


def _live_key(home: Path, cfg: Config, dev: str, d: date) -> str:
    import hashlib  # noqa: PLC0415

    from . import __version__  # noqa: PLC0415
    from .config import chrome_user_data_dir  # noqa: PLC0415

    paths = Paths(home)
    chrome = chrome_user_data_dir()
    prof = {}
    try:
        for p in sorted(chrome.iterdir()):
            if p.is_dir() and (p.name == "Default" or p.name.startswith("Profile ")):
                prof[p.name] = [_stat(p / "History"), _stat(p / "History-journal")]
    except OSError:
        pass
    phone = {}
    root = android.inbox(home)
    try:
        for dev_dir in sorted(x for x in root.iterdir() if x.is_dir()):
            for i in range(-2, 3):
                f = dev_dir / f"usage-{(d + timedelta(days=i)).isoformat()}.jsonl"
                phone[f"{dev_dir.name}/{f.name}"] = _stat(f)
    except OSError:
        pass
    start, end = cfg.clock.bounds(d)
    parts = {
        "v": LIVE_CACHE_VERSION, "pipestory": __version__, "day": d.isoformat(), "config": repr(cfg), "device": dev,
        "bounds": [start.isoformat(), end.isoformat()], "spool": _stat(paths.spool / f"{d.isoformat()}.jsonl"),
        "chrome": [str(chrome), _stat(chrome / "Local State"), prof], "phone": phone,
        # 0.16: a pause or resume changes what is dropped from Chrome and the phone
        "pause": [_stat(home / "pause_log.jsonl"), _stat(home / "pause_until")],
    }
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def _cache_dir(home: Path) -> Path:
    return home / "cache" / "stats-live"


def _live_day(home: Path, cfg: Config, dev: str, d: date) -> dict:
    """One unbuilt day: its timeline rows (SEG_SQL), app/site categories and phone app
    labels, from the cache when its inputs did not change, else built in memory."""
    import time  # noqa: PLC0415

    key = _live_key(home, cfg, dev, d)
    f = _cache_dir(home) / f"{d.isoformat()}.json"
    try:
        doc = json.loads(f.read_text(encoding="utf-8"))
        if doc.get("key") == key and 0 <= time.time() - doc.get("made", 0) < LIVE_CACHE_MAX_AGE:
            doc["rows"] = [(date.fromisoformat(r[0]), r[1], r[2], r[3], datetime.fromisoformat(r[4]), datetime.fromisoformat(r[5]), r[6], r[7])
                           for r in doc["rows"]]
            return doc
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        pass
    con = live_con(home, cfg, [d])
    try:
        rows = con.execute(_seg_sql(), [d, d]).fetchall()
        apps, doms = _cats(con)
        labels = dict(android._labels)  # noqa: SLF001 - what load_labels(con) left for this day
    finally:
        con.close()
    doc = {"key": key, "made": time.time(), "day": d.isoformat(), "rows": rows, "apps": apps, "domains": doms, "labels": labels}
    tmp = f.with_suffix(f".{os.getpid()}.tmp")
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(doc | {"rows": [[r[0].isoformat(), *r[1:4], r[4].isoformat(), r[5].isoformat(), *r[6:]] for r in rows]},
                                  separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, f)
        for old in f.parent.glob("*.json"):  # days that are long built
            if old.stem < (d - timedelta(days=LIVE_DAYS + 2)).isoformat():
                old.unlink(missing_ok=True)
    except OSError:  # read-only folder, or another answer is reading it (Windows): next time
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return doc


def live_rows(home: Path, cfg: Config, days: list[date]) -> tuple[list[tuple], dict, dict]:
    """Rows (SEG_SQL order), app and site categories of the unbuilt days, each day built
    at most once while its inputs are unchanged. Leaves the phone app labels of these
    days loaded, as building them together in one database does."""
    dev = _device(home)
    docs = [_live_day(home, cfg, dev, d) for d in sorted(days)]
    rows = sorted((r for doc in docs for r in doc["rows"]), key=lambda r: (r[1], r[4]))
    apps: dict = {}
    doms: dict = {}
    labels: dict = {}
    for doc in docs:
        apps |= doc["apps"]
        doms |= doc["domains"]
        labels |= doc["labels"]
    android._labels.clear()  # noqa: SLF001
    android._labels.update(labels)  # noqa: SLF001
    return rows, apps, doms


class _Deny:
    """The denylists, matched once per app key and domain (not once per row)."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.apps: dict[str, bool] = {}
        self.doms: dict[str, bool] = {}

    def app(self, app: str) -> bool:
        v = self.apps.get(app)
        if v is None:
            v = self.apps[app] = app_matches(self.cfg.denylist_apps, app)
        return v

    def domain(self, dom: str) -> bool:
        v = self.doms.get(dom)
        if v is None:
            v = self.doms[dom] = domain_matches(self.cfg.denylist_domains, dom)
        return v


def _rows(raw, deny: _Deny, only: set[date] | None = None) -> list[Seg]:
    out = []
    for sd, dev, app, state, s, e, sec, dom in raw:
        if only is not None and sd not in only:
            continue
        if deny.app(app):
            continue
        if dom and deny.domain(dom):
            dom = None
        out.append(Seg(sd, dev, app, state, s, e, int(sec), dom))
    return out


def load(con, home: Path, cfg: Config, a: date, b: date, today: date, app: str | None = None) -> tuple[list[Seg], dict, dict, list[date]]:
    """Segments of [a, b] from the open journal (`con`, may be None) plus the unbuilt
    recent days built live. `app`: only that app's segments (its name as the page shows it).
    Returns (segments, app categories, domain categories, live days)."""
    deny = _Deny(cfg)
    built = _built(con, a, b)
    live = [d for d in _days(a, b) if d not in built and today - timedelta(days=LIVE_DAYS) <= d <= today]
    lraw: list = []
    app_c, dom_c = _cats(con)
    if live:  # first: the live days' phone labels decide names
        lraw, la, ld = live_rows(home, cfg, live)
        app_c, dom_c = la | app_c, ld | dom_c
    keys = None
    if app is not None:
        want = app.strip().lower()
        cand = {r[2] for r in lraw}
        if con is not None and built:
            cand |= {r[0] for r in con.execute(
                "SELECT DISTINCT app_key FROM silver_activity_timeline WHERE story_date BETWEEN ? AND ? AND app_key IS NOT NULL", [a, b]).fetchall()}
        keys = sorted(k for k in cand if name_of(k).lower() == want)
        if not keys:
            return [], app_c, dom_c, live
        lraw = [r for r in lraw if r[2] in keys]
    segs = _rows(con.execute(_seg_sql(keys), [a, b, *(keys or [])]).fetchall(), deny, built) if con is not None and built else []
    if live:
        segs += _rows(lraw, deny, set(live))
    return segs, app_c, dom_c, live


# ---------------------------------------------------------------- reckoning --


def name_of(app: str) -> str:
    from .story import app_name  # noqa: PLC0415

    return app_name(app)


def _category(app: str, domain: str | None, app_c: dict, dom_c: dict, cfg: Config) -> str:
    if domain:
        dm = domain.lower()
        if dm in dom_c:
            return dom_c[dm]
        if domain_matches(cfg.work_allowlist_domains, dm):
            return "work"
        for c, pats in DOMAIN_CATS.items():
            if domain_matches(pats, dm):
                return c
        return "browsing"
    k = app.lower()
    c = app_c.get(k)
    if c and c != "phone":
        return c
    if k in _APP_CAT:
        return _APP_CAT[k]
    return "other"


def category(seg: Seg, app_c: dict, dom_c: dict, cfg: Config) -> str:
    return _category(seg.app, seg.domain, app_c, dom_c, cfg)


class _Memo:
    """Names and categories of one answer, worked out once per app key / domain (the
    patterns are matched once, not once per segment)."""

    def __init__(self, cfg: Config, app_c: dict, dom_c: dict):
        self.cfg, self.app_c, self.dom_c = cfg, app_c, dom_c
        self.names: dict[str, str] = {}
        self.cats: dict[tuple, str] = {}

    def name(self, app: str) -> str:
        v = self.names.get(app)
        if v is None:
            v = self.names[app] = name_of(app)
        return v

    def cat(self, app: str, domain: str | None) -> str:
        k = (app, domain)
        v = self.cats.get(k)
        if v is None:
            v = self.cats[k] = _category(app, domain, self.app_c, self.dom_c, self.cfg)
        return v


def sessions(segs: list[Seg]) -> Counter:
    """Sessions per app key: a new one when the device switches app or after a minute away."""
    n: Counter = Counter()
    last: dict[str, tuple[str, datetime]] = {}
    for s in sorted(segs, key=lambda x: (x.device, x.start)):
        prev = last.get(s.device)
        if prev is None or prev[0] != s.app or (s.start - prev[1]).total_seconds() > SESSION_GAP:
            n[s.app] += 1
        last[s.device] = (s.app, max(s.end, prev[1]) if prev and prev[0] == s.app else s.end)
    return n


def focus_runs(segs: list[Seg]) -> list[list[Seg]]:
    """Runs of PC work (active segments with gaps under 10 min) that lasted FOCUS_BLOCK or more."""
    runs: list[list] = []
    for s in sorted((x for x in segs if not x.phone and x.state == "active"), key=lambda x: (x.device, x.start)):
        if runs and runs[-1][0] == s.device and s.start - runs[-1][1] < FOCUS_GAP:
            runs[-1][1] = max(runs[-1][1], s.end)
            runs[-1][2] += s.sec
            runs[-1][3].append(s)
        else:
            runs.append([s.device, s.end, s.sec, [s]])
    return [r[3] for r in runs if r[2] >= FOCUS_BLOCK]


def focus_blocks(segs: list[Seg]) -> list[int]:
    """Active seconds of each focus run."""
    return [sum(x.sec for x in r) for r in focus_runs(segs)]


_HOURS = [timedelta(hours=i) for i in range(25)]


def _split_from(start: datetime, s: datetime, e: datetime) -> list[tuple[int, int]]:
    """(hour index from `start` 0..23, seconds) pieces of [s, e)."""
    out = []
    i0 = max(0, int((s - start).total_seconds() // 3600))
    i1 = min(23, int(((e - start).total_seconds() - 1e-6) // 3600))
    for i in range(i0, i1 + 1):
        a = max(s, start + _HOURS[i])
        b = min(e, start + _HOURS[i + 1])
        sec = int(round((b - a).total_seconds()))
        if sec > 0:
            out.append((i, sec))
    return out


def _split_hours(cfg: Config, d: date, s: datetime, e: datetime) -> list[tuple[int, int]]:
    """(hour index from the day start 0..23, seconds) pieces of [s, e)."""
    return _split_from(cfg.clock.bounds(d)[0], s, e)


def summarize(segs: list[Seg], cfg: Config, app_c: dict, dom_c: dict, memo: _Memo | None = None) -> dict:
    """Totals, apps, sites, categories of a list of segments (any number of days)."""
    memo = memo or _Memo(cfg, app_c, dom_c)
    pc = sum(s.sec for s in segs if not s.phone)
    ph = sum(s.sec for s in segs if s.phone)
    total = pc + ph
    sess = sessions(segs)
    apps: dict[str, dict] = {}
    sites: dict[str, dict] = {}
    cats: Counter = Counter()
    for s in segs:
        nm = memo.name(s.app)
        k = nm.lower()
        a = apps.get(k)
        if a is None:
            a = apps[k] = {"name": nm, "keys": set(), "sec": 0, "pc_sec": 0, "phone_sec": 0, "category": None, "cat_sec": Counter()}
        a["keys"].add(s.app)
        a["sec"] += s.sec
        a["phone_sec" if s.phone else "pc_sec"] += s.sec
        c = memo.cat(s.app, s.domain)
        cats[c] += s.sec
        a["cat_sec"][memo.cat(s.app, None)] += s.sec
        if s.domain:
            st = sites.get(s.domain)
            if st is None:
                st = sites[s.domain] = {"domain": s.domain, "sec": 0, "visits": 0, "category": c}
            st["sec"] += s.sec
            st["visits"] += 1
    pct = (lambda x: round(100 * x / total) if total else 0)
    app_list = []
    for a in sorted(apps.values(), key=lambda x: (-x["sec"], x["name"])):
        dev = "both" if a["pc_sec"] and a["phone_sec"] else ("phone" if a["phone_sec"] else "pc")
        app_list.append({
            "name": a["name"], "keys": sorted(a["keys"]), "sec": a["sec"], "pct": pct(a["sec"]), "device": dev,
            "pc_sec": a["pc_sec"], "phone_sec": a["phone_sec"], "sessions": sum(sess[k] for k in a["keys"]),
            "category": a["cat_sec"].most_common(1)[0][0],
        })
    site_list = [x | {"pct": pct(x["sec"])} for x in sorted(sites.values(), key=lambda x: (-x["sec"], x["domain"]))]
    runs = focus_runs(segs)
    focus = [sum(x.sec for x in r) for r in runs]
    # focused time: the runs without their scrolling (YouTube inside a work block is not focus)
    focused = sum(x.sec for r in runs for x in r if memo.cat(x.app, x.domain) not in SCROLL)
    scroll = sum(v for c, v in cats.items() if c in SCROLL)
    return {
        "screen_sec": total, "pc_sec": pc, "phone_sec": ph, "sessions": sum(sess.values()),
        "devices": sorted({("phone" if s.phone else "pc") + ":" + s.device for s in segs}),
        "apps": app_list, "sites": site_list,
        "categories": [{"key": c, "sec": v, "pct": pct(v)} for c, v in sorted(cats.items(), key=lambda kv: (-kv[1], kv[0]))],
        "focus_sec": focused, "focus_blocks": len(focus), "longest_focus_sec": max(focus, default=0),
        "scroll_sec": scroll, "focus_pct": pct(focused), "scroll_pct": pct(scroll),
    }


def _local_hour(cfg: Config, i: int) -> int:
    return (cfg.clock.day_start.hour + i) % 24


def _pieces(segs: list[Seg], cfg: Config, d: date, memo: _Memo) -> list[tuple[int, int, str, bool]]:
    """Every segment cut at the hours of day d, in segment order: (hour index, seconds,
    app name, phone). Cut once for the bars and the chapters."""
    start = cfg.clock.bounds(d)[0]
    return [(i, sec, memo.name(s.app), s.phone) for s in segs for i, sec in _split_from(start, s.start, s.end)]


def hourly(segs: list[Seg], cfg: Config, d: date, pieces: list | None = None) -> list[dict]:
    """24 bars from the day start: PC and phone seconds and the hour's top app."""
    pieces = pieces if pieces is not None else _pieces(segs, cfg, d, _Memo(cfg, {}, {}))
    h0 = cfg.clock.day_start.hour
    bars = [{"hour": (h0 + i) % 24, "pc_sec": 0, "phone_sec": 0, "apps": Counter()} for i in range(24)]
    for i, sec, nm, phone in pieces:
        bars[i]["phone_sec" if phone else "pc_sec"] += sec
        bars[i]["apps"][nm] += sec
    for b in bars:
        top = b.pop("apps").most_common(1)
        b["top_app"] = top[0][0] if top else None
    return bars


def daily(segs: list[Seg], days: list[date], memo: _Memo | None = None) -> list[dict]:
    name = memo.name if memo else name_of
    by: dict[date, dict] = {d: {"date": d.isoformat(), "pc_sec": 0, "phone_sec": 0, "apps": Counter()} for d in days}
    for s in segs:
        b = by.get(s.day)
        if b is not None:
            b["phone_sec" if s.phone else "pc_sec"] += s.sec
            b["apps"][name(s.app)] += s.sec
    out = []
    for d in days:
        b = by[d]
        top = b.pop("apps").most_common(1)
        out.append(b | {"top_app": top[0][0] if top else None})
    return out


def chapters(bars: list[dict], segs: list[Seg], cfg: Config, d: date, pieces: list | None = None) -> list[dict]:
    """Morning (day start -> 12:00), Afternoon (12-18), Night (18 -> day end)."""
    pieces = pieces if pieces is not None else _pieces(segs, cfg, d, _Memo(cfg, {}, {}))
    ds = cfg.clock.day_start.hour
    out = []
    for key, _h0, _h1 in CHAPTERS:
        idx = [i for i in range(24) if _chapter_of(ds + i) == key]
        if not idx:
            continue
        apps: Counter = Counter()
        lo, hi = min(idx), max(idx) + 1
        pc = ph = 0
        for i, sec, nm, phone in pieces:
            if lo <= i < hi:
                apps[nm] += sec
                if phone:
                    ph += sec
                else:
                    pc += sec
        top = apps.most_common(2)
        out.append({"key": key, "from": f"{(ds + lo) % 24:02d}:00", "to": f"{(ds + hi) % 24:02d}:00",
                    "sec": pc + ph, "pc_sec": pc, "phone_sec": ph, "top_apps": [a for a, _ in top]})
    return out


def _chapter_of(h_abs: int) -> str:
    """h_abs: local hour counted from the day start's midnight (may be >= 24 after midnight)."""
    for key, h0, h1 in CHAPTERS:
        if h0 <= h_abs < h1:
            return key
    return "night" if h_abs >= 18 else "morning"


# ----------------------------------------------------------------- baseline --


BASE_SQL = """
    WITH s AS (
        SELECT story_date, device_id, app_key, start_utc, duration_sec,
               lag(app_key) OVER w AS pa, lag(end_utc) OVER w AS pe
        FROM silver_activity_timeline
        WHERE story_date BETWEEN ? AND ? AND app_key IS NOT NULL AND duration_sec > 0
          AND (state = 'active' OR (state = 'passive' AND device_id NOT LIKE 'android-%'))
        WINDOW w AS (PARTITION BY story_date, device_id ORDER BY start_utc))
    SELECT story_date, sum(duration_sec),
           count(*) FILTER (WHERE pa IS NULL OR pa <> app_key OR epoch(start_utc - pe) > ?)
    FROM s GROUP BY 1 ORDER BY 1"""


def daily_totals(con, a: date, b: date) -> dict[date, tuple[int, int]]:
    """{day: (screen seconds, sessions)} of built days in [a, b]: one query over the whole
    baseline window (sessions with a window function)."""
    if con is None:
        return {}
    return {r[0]: (int(r[1] or 0), int(r[2] or 0)) for r in con.execute(BASE_SQL, [a, b, SESSION_GAP]).fetchall() if r[1]}


def app_totals(con, keys: list[str], a: date, b: date) -> dict[str, int]:
    """{app key: seconds} over the built days in [a, b]: one GROUP BY for all apps."""
    if con is None or not keys:
        return {}
    q = ",".join("?" * len(keys))
    return {r[0]: int(r[1]) for r in con.execute(
        "SELECT app_key, sum(coalesce(active_sec,0) + CASE WHEN device_id LIKE 'android-%' THEN 0 ELSE coalesce(passive_sec,0) END) "
        f"FROM fct_app_usage_daily WHERE story_date BETWEEN ? AND ? AND app_key IN ({q}) GROUP BY 1", [a, b, *keys]).fetchall() if r[1]}


def baseline(totals: dict[date, tuple[int, int]], start: date, kind: str) -> dict:
    """The owner's usual day before `start`: mean screen time and sessions of the days
    with data in the window (28 days; 90 before a month). Needs MIN_BASELINE days."""
    a = start - timedelta(days=BASELINE_DAYS[kind])
    xs = [v for d, v in totals.items() if a <= d < start and v[0] > 0]
    if len(xs) < MIN_BASELINE:
        return {"days": len(xs), "screen_sec": None, "sessions": None, "needs": MIN_BASELINE}
    return {"days": len(xs), "screen_sec": int(statistics.mean(x[0] for x in xs)), "sessions": int(round(statistics.mean(x[1] for x in xs))),
            "needs": MIN_BASELINE, "window_days": BASELINE_DAYS[kind]}


def delta_pct(v: float | None, usual: float | None) -> int | None:
    if v is None or not usual:
        return None
    return int(round(100 * (v - usual) / usual))


def focus_streak(con, end: date, live_longest: dict[date, int]) -> int:
    """Days in a row up to `end` with a focus block of STREAK_BLOCK or more (today, still
    running, does not break the streak when it has none yet)."""
    longest: dict[date, int] = {}
    if con is not None:
        for d, v in con.execute(
            "SELECT story_date, CAST(json_extract(metrics_json, '$.focus.longest_arc.active_sec') AS BIGINT) FROM gold_daily_metrics "
            "WHERE story_date BETWEEN ? AND ?", [end - timedelta(days=120), end]).fetchall():
            longest[d] = int(v or 0)
    longest |= live_longest
    n, d = 0, end
    if longest.get(d, 0) < STREAK_BLOCK:
        d -= timedelta(days=1)
    while longest.get(d, 0) >= STREAK_BLOCK:
        n += 1
        d -= timedelta(days=1)
    return n


# ---------------------------------------------------------------- the story --


def T(key: str, lang: str, **kw) -> str:
    return i18n.t(f"story.stats_page.{key}", lang, **kw)


def dur(sec: int | float, lang: str) -> str:
    return i18n.fmt_dur(sec, lang, "long")


def hour_label(h: int, lang: str) -> str:
    """7 PM / pukul 19.00 (callouts and prose)."""
    if lang == "id":
        return f"{h:02d}.00"
    return f"{(h % 12) or 12} {'AM' if h < 12 else 'PM'}"


def clock_label(hm: str | None, lang: str) -> str | None:
    if not hm:
        return None
    return hm.replace(":", ".") if lang == "id" else hm


def episode_opening(home: Path, d: date, lang: str) -> dict | None:
    """The day's episode (title, no, first sentence of its hook) when it is in `lang`."""
    p = Paths(home).episodes / f"{d.isoformat()}.json"
    try:
        ep = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (ep.get("language") or "en") != lang:
        return {"date": d.isoformat(), "title": ep.get("title"), "episode_no": ep.get("episode_no"), "opening": None}
    hook = (ep.get("hook") or "").strip()
    m = re.match(r"(.+?[.!?…])(\s|$)", hook)
    first = (m.group(1) if m else hook)[:240] or None
    return {"date": d.isoformat(), "title": ep.get("title"), "episode_no": ep.get("episode_no"), "opening": first}


def _voice_key(voice: str) -> str:
    return voice if voice in VOICES else "coach"


def unusual_app(top: list[dict], usual: dict[str, float]) -> dict | None:
    """The app furthest above its own usual (>= 20 min and >= 50% more), if any."""
    best = None
    for a in top[:8]:
        u = usual.get(a["name"].lower())
        if u is None:
            continue
        diff = a["sec"] - u
        if diff >= 20 * 60 and (u == 0 or diff >= 0.5 * u) and (best is None or diff > best[1]):
            best = (a, diff, u)
    if not best:
        return None
    return {"name": best[0]["name"], "sec": best[0]["sec"], "usual_sec": int(best[2])}


def narrative(f: dict, lang: str, voice: str, register: str | None, opening: str | None) -> dict:
    """The written paragraph and the chart callouts, from facts only."""
    kind = f["period"]["kind"]
    s = f["summary"]
    v = _voice_key(voice)
    if not s["screen_sec"]:
        out = {"paragraph": [T(f"empty.{kind}", lang)], "callouts": [], "chapters": {}}
        return _register(out, register)
    para: list[str] = [opening or T(f"voice.{v}.open_{kind}", lang)]
    total, pc, ph = s["screen_sec"], s["pc_sec"], s["phone_sec"]
    days_with = f["period"]["days_with_data"]
    if kind == "day":
        if ph and pc:
            para.append(T("day.total_both", lang, total=dur(total, lang), pc=dur(pc, lang), phone=dur(ph, lang)))
        else:
            para.append(T("day.total_phone" if ph else "day.total_pc", lang, total=dur(total, lang)))
    else:
        para.append(T(f"{kind}.total", lang, total=dur(total, lang), days=days_with, avg=dur(f["headline"]["avg_day_sec"], lang)))
    b = f["baseline"]
    dp = f["headline"]["screen_delta_pct"]
    if b["screen_sec"] is None:
        para.append(T("usual.none", lang, n=b["needs"]))
    elif dp is not None and dp >= 10:
        para.append(T(f"usual.more_{kind if kind == 'day' else 'avg'}", lang, pct=dp, usual=dur(b["screen_sec"], lang)))
    elif dp is not None and dp <= -10:
        para.append(T(f"usual.less_{kind if kind == 'day' else 'avg'}", lang, pct=-dp, usual=dur(b["screen_sec"], lang)))
    else:
        para.append(T("usual.same", lang, usual=dur(b["screen_sec"], lang)))
    apps = s["apps"]
    if apps:
        a0 = apps[0]
        if len(apps) > 1 and apps[1]["sec"] >= 10 * 60:
            para.append(T("top.pair", lang, app=a0["name"], time=dur(a0["sec"], lang), pct=a0["pct"], app2=apps[1]["name"], time2=dur(apps[1]["sec"], lang)))
        else:
            para.append(T("top.single", lang, app=a0["name"], time=dur(a0["sec"], lang), pct=a0["pct"]))
    un = f.get("unusual")
    if un and un["usual_sec"] < 60:
        para.append(T("unusual_new", lang, app=un["name"], time=dur(un["sec"], lang)))
    elif un:
        para.append(T("unusual", lang, app=un["name"], time=dur(un["sec"], lang), usual=dur(un["usual_sec"], lang)))
    callouts = []
    if kind == "day":
        pk = f.get("peak")
        if pk:
            para.append(T("day.peak", lang, hour=hour_label(pk["hour"], lang), app=pk["top_app"]))
            callouts.append({"at": pk["index"], "text": T("callout.peak_hour", lang, hour=hour_label(pk["hour"], lang), app=pk["top_app"])})
        h = f["headline"]
        if h.get("first_local") and h.get("last_local"):
            para.append(T("day.span", lang, first=clock_label(h["first_local"], lang), last=clock_label(h["last_local"], lang)))
    else:
        bars = [x for x in f["bars"] if x["pc_sec"] + x["phone_sec"] > 0]
        if len(bars) >= 2:
            hi = max(bars, key=lambda x: x["pc_sec"] + x["phone_sec"])
            lo = min(bars, key=lambda x: x["pc_sec"] + x["phone_sec"])
            wd = lambda x: i18n.weekday_name(date.fromisoformat(x["date"]), lang)  # noqa: E731
            para.append(T("range.busiest", lang, day=wd(hi), time=dur(hi["pc_sec"] + hi["phone_sec"], lang), quiet=wd(lo),
                          qtime=dur(lo["pc_sec"] + lo["phone_sec"], lang)))
            callouts.append({"at": f["bars"].index(hi), "text": T("callout.busiest_day", lang, day=wd(hi), app=hi["top_app"])})
    if s["focus_sec"] or s["scroll_sec"]:
        if s["focus_sec"] and s["scroll_sec"]:
            key = "share.focus_more" if s["focus_sec"] >= s["scroll_sec"] else "share.scroll_more"
            para.append(T(key, lang, focus=s["focus_pct"], scroll=s["scroll_pct"], ftime=dur(s["focus_sec"], lang), stime=dur(s["scroll_sec"], lang)))
        elif s["focus_sec"]:
            para.append(T("share.focus_only", lang, focus=s["focus_pct"], ftime=dur(s["focus_sec"], lang)))
        else:
            para.append(T("share.scroll_only", lang, scroll=s["scroll_pct"], stime=dur(s["scroll_sec"], lang)))
    if f["streak"] >= 2:
        para.append(T("streak", lang, n=f["streak"]))
    if f.get("top_artist"):  # 0.15 music: one line, only when the soundtrack is shown
        para.append(T("top_artist", lang, artist=f["top_artist"]))
    para.append(T(f"voice.{v}.close", lang))
    ch = {}
    for c in f.get("chapters", []):
        if not c["sec"]:
            ch[c["key"]] = T("chapter.empty", lang)
            continue
        line = T("chapter.line", lang, time=dur(c["sec"], lang), app=c["top_apps"][0])
        if c["phone_sec"] and c["phone_sec"] >= 0.5 * c["sec"]:
            line += " " + T("chapter.phone_most", lang, phone=dur(c["phone_sec"], lang))
        elif c["phone_sec"] >= 5 * 60:
            line += " " + T("chapter.phone_some", lang, phone=dur(c["phone_sec"], lang))
        ch[c["key"]] = line
    return _register({"paragraph": para, "callouts": callouts, "chapters": ch}, register)


def top_artist(con, cfg: Config, a: date, b: date) -> str | None:
    """The artist heard most in the period (silver_music_tracks), unless the soundtrack is
    turned off; music only unless `[music] counts = "everything"`."""
    from . import music  # noqa: PLC0415

    ms = music.settings(cfg)
    if ms["show"] == "off" or con is None:
        return None
    try:
        r = con.execute(
            "SELECT artist FROM silver_music_tracks WHERE story_date BETWEEN ? AND ? AND artist IS NOT NULL"
            + (" AND is_music" if ms["counts"] == "music" else "")
            + " GROUP BY artist HAVING sum(listened_sec) >= 600 ORDER BY sum(listened_sec) DESC, artist LIMIT 1",
            [a, b],
        ).fetchone()
    except Exception:  # noqa: BLE001  (an older data file without the table)
        return None
    return r[0] if r else None


def _register(out: dict, register: str | None) -> dict:
    if register == "gue-lo":
        from .narrator.template import to_gue_lo  # noqa: PLC0415

        return to_gue_lo(out)
    return out


# --------------------------------------------------------------------- show --


def _voice_and_register(home: Path, cfg: Config, d: date, lang: str) -> tuple[str, str | None]:
    from .modes.common import voice_of_day  # noqa: PLC0415

    voice = voice_of_day(home, cfg, d)
    if lang != "id":
        return voice, None
    from .narrator.engine import episode_register, owner_style  # noqa: PLC0415

    try:
        st = owner_style(home, cfg, voice, lang)
    except Exception:  # noqa: BLE001 - no style sample is fine
        st = None
    return voice, episode_register(cfg, home, voice, lang, st)


def show(home: Path, kind: str, d: date, today: date | None = None, lang: str | None = None) -> dict:
    cfg = Config.load(home)
    today = today or cfg.clock.today()
    if kind not in PERIODS:
        raise ValueError(f"period must be one of {', '.join(PERIODS)}")
    con, busy = _open(home)
    try:
        return _show(con, busy, home, cfg, kind, d, today, lang)
    finally:
        if con is not None:
            con.close()


def _show(con, busy: bool, home: Path, cfg: Config, kind: str, d: date, today: date, lang: str | None) -> dict:
    a, b = period_bounds(kind, d)
    days = _days(a, b)
    segs, app_c, dom_c, live = load(con, home, cfg, a, b, today)
    memo = _Memo(cfg, app_c, dom_c)
    s = summarize(segs, cfg, app_c, dom_c, memo)
    span: dict[date, list[datetime]] = {}  # day -> [first start, last end], one pass
    by_live: dict[date, list[Seg]] = {x: [] for x in live}
    for x in segs:
        sp = span.get(x.day)
        if sp is None:
            span[x.day] = [x.start, x.end]
        else:
            if x.start < sp[0]:
                sp[0] = x.start
            if x.end > sp[1]:
                sp[1] = x.end
        if x.day in by_live:
            by_live[x.day].append(x)
    with_data = sorted(span)
    totals = daily_totals(con, a - timedelta(days=BASELINE_DAYS[kind]), b)
    base = baseline(totals, a, kind)
    avg_day = int(s["screen_sec"] / len(with_data)) if with_data else 0
    sess_day = round(s["sessions"] / len(with_data)) if with_data else 0
    clock = cfg.clock
    tz = clock.tz
    ds_min = clock.day_start.hour * 60 + clock.day_start.minute
    firsts = [tz.to_local(span[dd][0]) for dd in with_data]
    lasts = [tz.to_local(span[dd][1]) for dd in with_data]

    def med(ts: list[datetime]) -> str | None:
        if not ts:
            return None
        m = statistics.median_low([((t.hour * 60 + t.minute - ds_min) % 1440) for t in ts])
        v = (m + ds_min) % 1440
        return f"{v // 60:02d}:{v % 60:02d}"

    headline = {
        "screen_sec": s["screen_sec"], "pc_sec": s["pc_sec"], "phone_sec": s["phone_sec"], "sessions": s["sessions"],
        "devices": {"pc": sum(1 for x in s["devices"] if x.startswith("pc:")), "phone": sum(1 for x in s["devices"] if x.startswith("phone:"))},
        "avg_day_sec": avg_day, "sessions_day": sess_day,
        "screen_delta_pct": delta_pct(s["screen_sec"] if kind == "day" else avg_day, base["screen_sec"]) if with_data else None,
        "sessions_delta_pct": delta_pct(s["sessions"] if kind == "day" else sess_day, base["sessions"]) if with_data else None,
        "first_local": med(firsts), "last_local": med(lasts),
    }
    if kind == "day":
        pieces = _pieces(segs, cfg, d, memo)
        bars = hourly(segs, cfg, d, pieces)
        peak_i = max(range(24), key=lambda i: (bars[i]["pc_sec"] + bars[i]["phone_sec"], -i)) if s["screen_sec"] else None
        peak = ({"index": peak_i, "hour": bars[peak_i]["hour"], "sec": bars[peak_i]["pc_sec"] + bars[peak_i]["phone_sec"], "top_app": bars[peak_i]["top_app"]}
                if peak_i is not None else None)
        chaps = chapters(bars, segs, cfg, d, pieces)
    else:
        bars = daily(segs, days, memo)
        peak, chaps = None, []
    # each top app against its own usual day (built days before the range): one query
    usual_apps: dict[str, float] = {}
    if base["screen_sec"] is not None and s["apps"]:
        ua, ub = a - timedelta(days=BASELINE_DAYS[kind]), a - timedelta(days=1)
        base_days = max(1, base["days"])
        top = s["apps"][:8]
        per = app_totals(con, sorted({k for ap in top for k in ap["keys"]}), ua, ub)
        for ap in top:
            usual_apps[ap["name"].lower()] = sum(per.get(k, 0) for k in ap["keys"]) / base_days
    span_days = max(1, len(with_data))
    top_for_unusual = [x | {"sec": x["sec"] / span_days if kind != "day" else x["sec"]} for x in s["apps"]]
    unusual = unusual_app(top_for_unusual, usual_apps)
    live_longest = {dd: max(focus_blocks(xs), default=0) for dd, xs in by_live.items()}
    streak = focus_streak(con, min(b, today), live_longest)
    lang = lang or i18n.story_language(cfg)
    voice, register = _voice_and_register(home, cfg, b if kind == "day" else min(b, today), lang)
    ep = episode_opening(home, d, lang) if kind == "day" else None
    facts = {
        "period": {"kind": kind, "date": d.isoformat(), "from": a.isoformat(), "to": b.isoformat(), "days": len(days),
                   "days_with_data": len(with_data), "today": today.isoformat(),
                   "prev": shift(kind, d, -1).isoformat(), "next": shift(kind, d, 1).isoformat() if shift(kind, d, 1) <= today else None},
        "headline": headline,
        "baseline": base,
        "summary": s,
        "bars": bars,
        "bars_kind": "hour" if kind == "day" else "day",
        "peak": peak,
        "chapters": chaps,
        "unusual": unusual,
        "streak": streak,
        "episode": ep,
        "live_days": [x.isoformat() for x in live],
        "busy": busy,
        "language": lang,
        "voice": voice,
        "register": register,
    }
    if ta := top_artist(con, cfg, a, min(b, today)):
        facts["top_artist"] = ta
    facts["story"] = narrative(facts, lang, voice, register, (ep or {}).get("opening"))
    # trim what the page does not need
    s["apps"] = [x for x in s["apps"] if x["sec"] >= 30][:30]
    s["sites"] = [x for x in s["sites"] if x["sec"] >= 30][:15]
    s.pop("devices", None)
    return facts


def app_history(home: Path, name: str, d: date, weeks: int = 8, today: date | None = None) -> dict:
    """One app over the last `weeks` weeks up to d: time per week, average per active day,
    and the hours it is usually used (from the timeline of the last 28 days). Only this
    app's segments are read (the page asks for it when the app is tapped)."""
    cfg = Config.load(home)
    today = today or cfg.clock.today()
    end = min(d, today)
    a = period_bounds("week", end)[0] - timedelta(days=7 * (weeks - 1))
    con, busy = _open(home)
    try:
        mine, _ac, _dc, _live = load(con, home, cfg, a, end, today, app=name)
    finally:
        if con is not None:
            con.close()
    week_sec = [0] * weeks
    for s in mine:
        i = (s.day - a).days // 7
        if 0 <= i < weeks:
            week_sec[i] += s.sec
    week_rows = []
    for i in range(weeks):
        ws = a + timedelta(days=7 * i)
        week_rows.append({"from": ws.isoformat(), "to": (ws + timedelta(days=6)).isoformat(), "sec": week_sec[i]})
    recent_from = end - timedelta(days=28)
    hours = [0] * 24
    starts: dict[date, datetime] = {}
    h0 = cfg.clock.day_start.hour
    clock = cfg.clock
    for s in mine:
        if s.day <= recent_from:
            continue
        st = starts.get(s.day)
        if st is None:
            st = starts[s.day] = clock.bounds(s.day)[0]
        for i, sec in _split_from(st, s.start, s.end):
            hours[(h0 + i) % 24] += sec
    days_used = len({s.day for s in mine})
    top_h = max(range(24), key=lambda h: (hours[h], -h)) if any(hours) else None
    lang = i18n.story_language(cfg)
    total = sum(s.sec for s in mine)
    pc = sum(s.sec for s in mine if not s.phone)
    line = None
    if top_h is not None:
        part = _chapter_of(top_h if top_h >= cfg.clock.day_start.hour else top_h + 24)
        line = T("app.usual", lang, app=name_of(mine[0].app), avg=dur(total / max(1, days_used), lang), hour=hour_label(top_h, lang),
                 part=T(f"part.{part}", lang))
        _, reg = _voice_and_register(home, cfg, end, lang)
        line = _register({"x": line}, reg)["x"]
    return {
        "name": name_of(mine[0].app) if mine else name, "from": a.isoformat(), "to": end.isoformat(), "weeks": week_rows,
        "total_sec": total, "days_used": days_used, "avg_day_sec": int(total / days_used) if days_used else 0,
        "device": "both" if pc and total - pc else ("pc" if pc else ("phone" if total else None)),
        "sessions": sum(sessions(mine).values()), "hours": hours, "usual_hour": top_h, "line": line, "busy": busy,
    }
