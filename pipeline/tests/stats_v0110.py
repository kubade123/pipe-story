# The 0.11.0 Stats queries, frozen: test_stats.py (test_same_answers_as_0110) checks that the
# faster pipestory/stats.py answers exactly the same JSON. Do not edit (only the imports
# were made absolute).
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
written to the journal database. Ignored apps and sites are also dropped at query time
(settings changed after a day was built).

The paragraph is deterministic: templates in the story language (locales
`story.stats.*`), flavoured by the day's storyteller (Roast, Coach, Noir; souls get the
Coach flavour), Indonesian in the episode's register (aku/kamu or gue/lo, the same
`to_gue_lo` and checker as the template episodes). No LLM call, nothing leaves the PC.
If an episode of the day exists in the same language, its opening line is reused."""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from pipestory import i18n
from pipestory.config import Config, Paths
from pipestory.patterns import app_matches, domain_matches
from pipestory.sources import android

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


@dataclass
class Seg:
    day: date
    device: str
    app: str
    state: str
    start: datetime
    end: datetime
    sec: int
    domain: str | None

    @property
    def phone(self) -> bool:
        return android.is_phone(self.device)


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
      AND (t.state = 'active' OR (t.state = 'passive' AND t.device_id NOT LIKE 'android-%'))
    ORDER BY t.device_id, t.start_utc"""


def _open(home: Path):
    """The journal database read-only, or (None, busy) when missing or held by a build."""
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


def live_con(home: Path, cfg: Config, days: list[date]):
    """The given unbuilt days in a throwaway in-memory database, built with the morning
    run's own ingest and silver steps (denylists, scrubber), nothing written to disk."""
    import duckdb  # noqa: PLC0415

    from pipestory import db, ingest, model  # noqa: PLC0415
    from pipestory.config import chrome_user_data_dir  # noqa: PLC0415
    from pipestory.run import device_id  # noqa: PLC0415
    from pipestory.scrub import Scrubber  # noqa: PLC0415

    con = duckdb.connect(":memory:")
    for stmt in db.SCHEMA:
        con.execute(stmt)
    paths = Paths(home)
    scrub = Scrubber(cfg.internal_hostnames)
    try:
        dev = paths.device_id_file.read_text(encoding="utf-8").strip() or device_id(paths)
    except OSError:
        dev = "win-local"
    chrome = chrome_user_data_dir()
    for d in days:
        ingest.ingest_spool(con, cfg, paths.spool, d)
        try:
            ingest.ingest_chrome(con, cfg, chrome, dev, d)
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


def _rows(con, a: date, b: date, cfg: Config, only: set[date] | None = None) -> list[Seg]:
    out = []
    for sd, dev, app, state, s, e, sec, dom in con.execute(SEG_SQL, [a, b]).fetchall():
        if only is not None and sd not in only:
            continue
        if app_matches(cfg.denylist_apps, app):
            continue
        if dom and domain_matches(cfg.denylist_domains, dom):
            dom = None
        out.append(Seg(sd, dev, app, state, s, e, int(sec), dom))
    return out


def load(home: Path, cfg: Config, a: date, b: date, today: date) -> tuple[list[Seg], dict, dict, list[date], bool]:
    """Segments of [a, b] from the journal plus the unbuilt recent days built live.
    Returns (segments, app categories, domain categories, live days, busy)."""
    con, busy = _open(home)
    try:
        built = _built(con, a, b)
        segs = _rows(con, a, b, cfg, built) if con is not None and built else []
        app_c, dom_c = _cats(con)
    finally:
        if con is not None:
            con.close()
    live = [d for d in _days(a, b) if d not in built and today - timedelta(days=LIVE_DAYS) <= d <= today]
    if live:
        lc = live_con(home, cfg, live)
        try:
            segs += _rows(lc, a, b, cfg, set(live))
            la, ld = _cats(lc)
            app_c, dom_c = la | app_c, ld | dom_c
        finally:
            lc.close()
    return segs, app_c, dom_c, live, busy


# ---------------------------------------------------------------- reckoning --


def name_of(app: str) -> str:
    from pipestory.story import app_name  # noqa: PLC0415

    return app_name(app)


def category(seg: Seg, app_c: dict, dom_c: dict, cfg: Config) -> str:
    if seg.domain:
        dm = seg.domain.lower()
        if dm in dom_c:
            return dom_c[dm]
        if domain_matches(cfg.work_allowlist_domains, dm):
            return "work"
        for c, pats in DOMAIN_CATS.items():
            if domain_matches(pats, dm):
                return c
        return "browsing"
    k = seg.app.lower()
    c = app_c.get(k)
    if c and c != "phone":
        return c
    if k in _APP_CAT:
        return _APP_CAT[k]
    return "other"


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


def _split_hours(cfg: Config, d: date, s: datetime, e: datetime) -> list[tuple[int, int]]:
    """(hour index from the day start 0..23, seconds) pieces of [s, e)."""
    start, _ = cfg.clock.bounds(d)
    out = []
    i0 = max(0, int((s - start).total_seconds() // 3600))
    i1 = min(23, int(((e - start).total_seconds() - 1e-6) // 3600))
    for i in range(i0, i1 + 1):
        a = max(s, start + timedelta(hours=i))
        b = min(e, start + timedelta(hours=i + 1))
        sec = int(round((b - a).total_seconds()))
        if sec > 0:
            out.append((i, sec))
    return out


def summarize(segs: list[Seg], cfg: Config, app_c: dict, dom_c: dict) -> dict:
    """Totals, apps, sites, categories of a list of segments (any number of days)."""
    pc = sum(s.sec for s in segs if not s.phone)
    ph = sum(s.sec for s in segs if s.phone)
    total = pc + ph
    sess = sessions(segs)
    apps: dict[str, dict] = {}
    sites: dict[str, dict] = {}
    cats: Counter = Counter()
    for s in segs:
        nm = name_of(s.app)
        k = nm.lower()
        a = apps.setdefault(k, {"name": nm, "keys": set(), "sec": 0, "pc_sec": 0, "phone_sec": 0, "category": None, "cat_sec": Counter()})
        a["keys"].add(s.app)
        a["sec"] += s.sec
        a["phone_sec" if s.phone else "pc_sec"] += s.sec
        c = category(s, app_c, dom_c, cfg)
        cats[c] += s.sec
        a["cat_sec"][category(Seg(s.day, s.device, s.app, s.state, s.start, s.end, s.sec, None), app_c, dom_c, cfg)] += s.sec
        if s.domain:
            st = sites.setdefault(s.domain, {"domain": s.domain, "sec": 0, "visits": 0, "category": c})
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
    focused = sum(x.sec for r in runs for x in r if category(x, app_c, dom_c, cfg) not in SCROLL)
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


def hourly(segs: list[Seg], cfg: Config, d: date) -> list[dict]:
    """24 bars from the day start: PC and phone seconds and the hour's top app."""
    bars = [{"hour": _local_hour(cfg, i), "pc_sec": 0, "phone_sec": 0, "apps": Counter()} for i in range(24)]
    for s in segs:
        for i, sec in _split_hours(cfg, d, s.start, s.end):
            bars[i]["phone_sec" if s.phone else "pc_sec"] += sec
            bars[i]["apps"][name_of(s.app)] += sec
    for b in bars:
        top = b.pop("apps").most_common(1)
        b["top_app"] = top[0][0] if top else None
    return bars


def daily(segs: list[Seg], days: list[date]) -> list[dict]:
    by: dict[date, dict] = {d: {"date": d.isoformat(), "pc_sec": 0, "phone_sec": 0, "apps": Counter()} for d in days}
    for s in segs:
        if s.day in by:
            by[s.day]["phone_sec" if s.phone else "pc_sec"] += s.sec
            by[s.day]["apps"][name_of(s.app)] += s.sec
    out = []
    for d in days:
        b = by[d]
        top = b.pop("apps").most_common(1)
        out.append(b | {"top_app": top[0][0] if top else None})
    return out


def chapters(bars: list[dict], segs: list[Seg], cfg: Config, d: date) -> list[dict]:
    """Morning (day start -> 12:00), Afternoon (12-18), Night (18 -> day end)."""
    ds = cfg.clock.day_start.hour
    out = []
    for key, _h0, _h1 in CHAPTERS:
        idx = [i for i in range(24) if _chapter_of(ds + i) == key]
        if not idx:
            continue
        apps: Counter = Counter()
        lo, hi = min(idx), max(idx) + 1
        pc = ph = 0
        for s in segs:
            for i, sec in _split_hours(cfg, d, s.start, s.end):
                if lo <= i < hi:
                    apps[name_of(s.app)] += sec
                    if s.phone:
                        ph += sec
                    else:
                        pc += sec
        top = apps.most_common(2)
        out.append({"key": key, "from": f"{_local_hour(cfg, lo):02d}:00", "to": f"{_local_hour(cfg, hi):02d}:00",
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


def daily_totals(home: Path, a: date, b: date) -> dict[date, tuple[int, int]]:
    """{day: (screen seconds, sessions)} of built days in [a, b] (one SQL query)."""
    con, _ = _open(home)
    if con is None:
        return {}
    try:
        return {r[0]: (int(r[1] or 0), int(r[2] or 0)) for r in con.execute(BASE_SQL, [a, b, SESSION_GAP]).fetchall() if r[1]}
    finally:
        con.close()


def app_daily(home: Path, keys: list[str], a: date, b: date) -> dict[date, int]:
    con, _ = _open(home)
    if con is None or not keys:
        return {}
    try:
        q = ",".join("?" * len(keys))
        return {r[0]: int(r[1]) for r in con.execute(
            "SELECT story_date, sum(coalesce(active_sec,0) + CASE WHEN device_id LIKE 'android-%' THEN 0 ELSE coalesce(passive_sec,0) END) "
            f"FROM fct_app_usage_daily WHERE story_date BETWEEN ? AND ? AND app_key IN ({q}) GROUP BY 1", [a, b, *keys]).fetchall() if r[1]}
    finally:
        con.close()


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


def focus_streak(home: Path, end: date, live_longest: dict[date, int]) -> int:
    """Days in a row up to `end` with a focus block of STREAK_BLOCK or more (today, still
    running, does not break the streak when it has none yet)."""
    con, _ = _open(home)
    longest: dict[date, int] = {}
    if con is not None:
        try:
            for d, v in con.execute(
                "SELECT story_date, CAST(json_extract(metrics_json, '$.focus.longest_arc.active_sec') AS BIGINT) FROM gold_daily_metrics "
                "WHERE story_date BETWEEN ? AND ?", [end - timedelta(days=120), end]).fetchall():
                longest[d] = int(v or 0)
        finally:
            con.close()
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


def _register(out: dict, register: str | None) -> dict:
    if register == "gue-lo":
        from pipestory.narrator.template import to_gue_lo  # noqa: PLC0415

        return to_gue_lo(out)
    return out


# --------------------------------------------------------------------- show --


def _voice_and_register(home: Path, cfg: Config, d: date, lang: str) -> tuple[str, str | None]:
    from pipestory.modes.common import voice_of_day  # noqa: PLC0415

    voice = voice_of_day(home, cfg, d)
    if lang != "id":
        return voice, None
    from pipestory.narrator.engine import episode_register, owner_style  # noqa: PLC0415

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
    a, b = period_bounds(kind, d)
    days = _days(a, b)
    segs, app_c, dom_c, live, busy = load(home, cfg, a, b, today)
    s = summarize(segs, cfg, app_c, dom_c)
    with_data = sorted({x.day for x in segs})
    totals = daily_totals(home, a - timedelta(days=BASELINE_DAYS[kind]), b)
    base = baseline(totals, a, kind)
    avg_day = int(s["screen_sec"] / len(with_data)) if with_data else 0
    sess_day = round(s["sessions"] / len(with_data)) if with_data else 0
    firsts, lasts = [], []
    tz = cfg.clock.tz
    ds_min = cfg.clock.day_start.hour * 60 + cfg.clock.day_start.minute
    for dd in with_data:
        ss = [x for x in segs if x.day == dd]
        firsts.append(tz.to_local(min(x.start for x in ss)))
        lasts.append(tz.to_local(max(x.end for x in ss)))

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
        bars = hourly(segs, cfg, d)
        peak_i = max(range(24), key=lambda i: (bars[i]["pc_sec"] + bars[i]["phone_sec"], -i)) if s["screen_sec"] else None
        peak = ({"index": peak_i, "hour": bars[peak_i]["hour"], "sec": bars[peak_i]["pc_sec"] + bars[peak_i]["phone_sec"], "top_app": bars[peak_i]["top_app"]}
                if peak_i is not None else None)
        chaps = chapters(bars, segs, cfg, d)
    else:
        bars = daily(segs, days)
        peak, chaps = None, []
    # each top app against its own usual day (built days before the range)
    usual_apps: dict[str, float] = {}
    if base["screen_sec"] is not None and s["apps"]:
        ua, ub = a - timedelta(days=BASELINE_DAYS[kind]), a - timedelta(days=1)
        base_days = max(1, base["days"])
        for ap in s["apps"][:8]:
            per = app_daily(home, ap["keys"], ua, ub)
            usual_apps[ap["name"].lower()] = sum(per.values()) / base_days
    span_days = max(1, len(with_data))
    top_for_unusual = [x | {"sec": x["sec"] / span_days if kind != "day" else x["sec"]} for x in s["apps"]]
    unusual = unusual_app(top_for_unusual, usual_apps)
    live_longest = {}
    for dd in live:
        blocks = focus_blocks([x for x in segs if x.day == dd])
        live_longest[dd] = max(blocks, default=0)
    streak = focus_streak(home, min(b, today), live_longest)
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
    facts["story"] = narrative(facts, lang, voice, register, (ep or {}).get("opening"))
    # trim what the page does not need
    s["apps"] = [x for x in s["apps"] if x["sec"] >= 30][:30]
    s["sites"] = [x for x in s["sites"] if x["sec"] >= 30][:15]
    s.pop("devices", None)
    return facts


def app_history(home: Path, name: str, d: date, weeks: int = 8, today: date | None = None) -> dict:
    """One app over the last `weeks` weeks up to d: time per week, average per active day,
    and the hours it is usually used (from the timeline of the last 28 days)."""
    cfg = Config.load(home)
    today = today or cfg.clock.today()
    end = min(d, today)
    a = period_bounds("week", end)[0] - timedelta(days=7 * (weeks - 1))
    segs, _ac, _dc, _live, busy = load(home, cfg, a, end, today)
    want = name.strip().lower()
    mine = [s for s in segs if name_of(s.app).lower() == want]
    week_rows = []
    for i in range(weeks):
        ws = a + timedelta(days=7 * i)
        we = ws + timedelta(days=6)
        sec = sum(s.sec for s in mine if ws <= s.day <= we)
        week_rows.append({"from": ws.isoformat(), "to": we.isoformat(), "sec": sec})
    recent = [s for s in mine if s.day > end - timedelta(days=28)]
    hours = [0] * 24
    for s in recent:
        for i, sec in _split_hours(cfg, s.day, s.start, s.end):
            hours[_local_hour(cfg, i)] += sec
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
