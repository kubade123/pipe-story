"""Story layer (PRD §4 steps 1-2, DATA_MODEL rule 7: facts are deterministic).

* `build_cast_day`   -> silver_cast_appearances for D, then dim_cast_member
                        rebuilt from every day's appearances.
* `build_story_beats` -> silver_story_beats for D.

Both read only silver/gold tables that already hold scrubbed text. The rules
are documented in docs/NARRATOR.md; keep the two in sync."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .config import Config
from .ingest import StepResult
from .patterns import domain_matches
from .scrub import Scrubber
from .sources import android
from .sources.android import PC_SQL, PHONE_SQL

# ----------------------------------------------------------- formatting ----

FRIENDLY_APPS = {
    "code.exe": "VS Code",
    "code - insiders.exe": "VS Code Insiders",
    "cursor.exe": "Cursor",
    "chrome.exe": "Chrome",
    "msedge.exe": "Edge",
    "firefox.exe": "Firefox",
    "windowsterminal.exe": "Windows Terminal",
    "powershell.exe": "PowerShell",
    "pwsh.exe": "PowerShell",
    "cmd.exe": "Command Prompt",
    "slack.exe": "Slack",
    "ms-teams.exe": "Teams",
    "teams.exe": "Teams",
    "zoom.exe": "Zoom",
    "dbeaver.exe": "DBeaver",
    "explorer.exe": "File Explorer",
    "winword.exe": "Word",
    "excel.exe": "Excel",
    "powerpnt.exe": "PowerPoint",
    "outlook.exe": "Outlook",
    "olk.exe": "Outlook",
    "notepad.exe": "Notepad",
    "obsidian.exe": "Obsidian",
    "spotify.exe": "Spotify",
    "discord.exe": "Discord",
    "whatsapp.exe": "WhatsApp",
    "telegram.exe": "Telegram",
    "calculatorapp.exe": "Calculator",
    "applicationframehost.exe": "a Store app",
    "idea64.exe": "IntelliJ IDEA",
    "pycharm64.exe": "PyCharm",
    "datagrip64.exe": "DataGrip",
    "datagrip.exe": "DataGrip",
    "ssms.exe": "SQL Server Management Studio",
    "postman.exe": "Postman",
    "docker desktop.exe": "Docker Desktop",
}


def app_name(app_key: str | None) -> str:
    if not app_key:
        return "unknown app"
    if android.is_package(app_key):
        return android.display_name(app_key)
    return FRIENDLY_APPS.get(app_key.lower()) or re.sub(r"\.exe$", "", app_key, flags=re.I)


def fmt_dur(sec: int | float) -> str:
    """Seconds -> '4h 40m' / '37m' / '0m'. Minutes are rounded."""
    m = int(round(float(sec) / 60.0))
    h, mm = divmod(m, 60)
    if h and mm:
        return f"{h}h {mm}m"
    if h:
        return f"{h}h"
    return f"{mm}m"


def minutes(sec: int | float) -> int:
    return int(round(float(sec) / 60.0))


# ------------------------------------------------------ title parsing ------

FILE_EXT = (
    "py|rs|sql|ts|tsx|js|jsx|mjs|svelte|vue|md|txt|json|toml|yaml|yml|ipynb|csv|tsv|parquet|xlsx|xlsm|xls|docx|doc|"
    "pptx|ppt|pdf|java|kt|go|rb|cs|cpp|cc|c|h|hpp|sh|ps1|psm1|html|css|scss|r|scala|dbt|tf|ini|cfg|xml|log"
)
R_FILE = re.compile(rf"(?<![\w./\\-])([A-Za-z0-9_][\w.()+-]{{0,80}}\.(?:{FILE_EXT}))(?![\w])", re.I)
# "file.py - project - Visual Studio Code" (also Cursor / VS Code Insiders); "●" marks unsaved
R_VSCODE = re.compile(r"^(?:●\s*)?(?P<file>.+?) - (?P<project>[^-][^\n]*?) - (?:Visual Studio Code(?: - Insiders)?|Cursor)$")
TITLE_SUFFIX = re.compile(r"\s+[-–—|]\s+(Visual Studio Code(?: - Insiders)?|Cursor|Google Chrome|Microsoft Edge|Mozilla Firefox|Slack)(\s+-\s+.*)?$")
IGNORED_FILES = {"index.html"}


def files_in(title: str | None) -> list[str]:
    if not title:
        return []
    out = []
    for m in R_FILE.finditer(title):
        f = m.group(1)
        if "[" in f or f.lower() in IGNORED_FILES:
            continue
        if f not in out:
            out.append(f)
    return out


def project_in(title: str | None) -> str | None:
    if not title:
        return None
    m = R_VSCODE.match(title.strip())
    if not m:
        return None
    p = m.group("project").strip()
    p = re.sub(r"\s*\[(?:WSL|SSH|Dev Container)[^\]]*\]\s*$", "", p).strip()
    if not p or "[" in p or len(p) > 60:
        return None
    return p


def clean_title(title: str | None) -> str:
    t = TITLE_SUFFIX.sub("", (title or "").strip()).strip()
    t = t.lstrip("● ").strip()
    return t[:80] + ("…" if len(t) > 80 else "")


# ------------------------------------------------------------- cast --------

ROLE_ORDER = ["villain", "temptation", "sidekick", "place", "extra"]
MIN_PLACE_APP_SEC = 600


@dataclass
class Appearance:
    cast_id: str
    kind: str  # app | domain | project | file
    ref_key: str
    display_name: str
    active_sec: int = 0
    visits: int = 0
    segments: int = 0
    first_utc: datetime | None = None
    last_utc: datetime | None = None
    role: str = "extra"
    reason: str = ""


BROWSER_APPS = {"chrome.exe"}
VISIT_SLACK = timedelta(minutes=2)
MIN_TRACKED_SPIRAL = timedelta(minutes=1)
# Sign-in pages, search and local dev servers are plumbing, not characters.
UTILITY_DOMAINS = ["google.com", "www.google.com", "accounts.*", "login.*", "auth.*", "localhost", "newtab", "*.local"]


def browser_windows(con, d: date) -> list[tuple[datetime, datetime]]:
    """When Chrome was in front (active or passive) according to the collector.
    Chrome history covers the whole day even when the collector was not running;
    beats and cast only use browsing the screen actually saw."""
    return [
        (s, e)
        for s, e in con.execute(
            "SELECT start_utc, end_utc FROM silver_activity_timeline WHERE story_date = ? AND state IN ('active','passive') "
            "AND lower(app_key) IN ('chrome.exe') ORDER BY start_utc",
            [d],
        ).fetchall()
    ]


def seen_on_screen(t: datetime, windows) -> bool:
    return any(s - VISIT_SLACK <= t <= e + VISIT_SLACK for s, e in windows)


def cast_id(kind: str, ref: str) -> str:
    return f"{kind}:{ref.lower()}"


def _timeline(con, d: date, where: str = PC_SQL):
    """The PC timeline (default) or the phone's (`where=PHONE_SQL`)."""
    return con.execute(
        "SELECT segment_id, start_utc, end_utc, app_key, title_scrubbed, state, duration_sec FROM silver_activity_timeline "
        f"WHERE story_date = ? AND {where} ORDER BY start_utc, segment_id",
        [d],
    ).fetchall()


def phone_label(app_key: str | None) -> str:
    """How a phone app appears among PC apps in a beat: 'Instagram (phone)'."""
    return f"{app_name(app_key)} (phone)"


PHONE_GAP = timedelta(minutes=3)
PHONE_BINGE_MIN = timedelta(minutes=30)


def collect_appearances(con, cfg: Config, scrubber: Scrubber, d: date) -> dict[str, Appearance]:
    apps: dict[str, Appearance] = {}

    def touch(kind, ref, name, t0, t1, sec=0, visits=0, segs=0):
        cid = cast_id(kind, ref)
        a = apps.get(cid)
        if not a:
            a = apps[cid] = Appearance(cid, kind, ref, name)
        a.active_sec += int(sec)
        a.visits += visits
        a.segments += segs
        a.first_utc = t0 if a.first_utc is None or t0 < a.first_utc else a.first_utc
        a.last_utc = t1 if a.last_utc is None or t1 > a.last_utc else a.last_utc

    for _sid, s, e, app, title, state, dur in _timeline(con, d):
        if state not in ("active", "passive") or not app:
            continue
        touch("app", app, app_name(app), s, e, dur, segs=1)
        if state != "active":
            continue
        for f in files_in(title):
            touch("file", f, f, s, e, dur, segs=1)
        p = project_in(title)
        if p:
            touch("project", p, p, s, e, dur, segs=1)
    # phone apps (Android companion): characters too, by launcher name
    for _sid, s, e, app, _title, state, dur in _timeline(con, d, PHONE_SQL):
        if state == "active" and app:
            touch("app", app, app_name(app), s, e, dur, segs=1)
    # domains: visits (already denylisted at ingest), attributed foreground seconds
    att = dict(
        con.execute(
            "SELECT a.domain, sum(t.duration_sec) FROM silver_tab_attribution a JOIN silver_activity_timeline t USING (segment_id) "
            "WHERE a.story_date = ? AND a.domain IS NOT NULL GROUP BY 1",
            [d],
        ).fetchall()
    )
    wins = browser_windows(con, d)
    per_dom: dict[str, list[datetime]] = defaultdict(list)
    for dom, t in con.execute(
        "SELECT domain, visit_utc FROM bronze_chrome_visits WHERE story_date = ? AND domain IS NOT NULL ORDER BY visit_utc", [d]
    ).fetchall():
        if seen_on_screen(t, wins):
            per_dom[dom].append(t)
    for dom, ts in per_dom.items():
        sd = scrubber.scrub_host(dom)
        if not sd or sd.startswith("["):
            continue
        touch("domain", sd, sd, ts[0], ts[-1], att.get(sd, 0) or 0, visits=len(ts))
    return apps


def assign_roles(cfg: Config, apps: dict[str, Appearance]) -> None:
    """Deterministic day roles (docs/NARRATOR.md §Cast):
    sidekick   = PC app with the most active seconds (a phone app never is);
    villain    = the file (else project) you came back to most: >= 2 separate
                 active segments, ties by time; else the work domain with the most
                 visits (>= 3);
    temptation = the non-work domain with the most visits (>= 2) or >= 10 min in
                 front; ties by foreground time, then name; with no such domain,
                 the phone app with the most time (>= 10 min);
    place      = other apps (PC or phone) with >= 10 min, other projects, files with >= 30 min,
                 work domains with >= 2 visits;
    extra      = everything else."""
    def by(kind):
        return [a for a in apps.values() if a.kind == kind]

    phone_apps = sorted((a for a in by("app") if android.is_package(a.ref_key)), key=lambda a: (-a.active_sec, a.cast_id))
    app_list = sorted((a for a in by("app") if not android.is_package(a.ref_key)), key=lambda a: (-a.active_sec, a.cast_id))
    side = next((a for a in app_list if a.ref_key.lower() not in ("applicationframehost.exe",)), None)
    if side and side.active_sec > 0:
        side.role, side.reason = "sidekick", "most time on screen"
    vill = None
    for kind in ("file", "project"):
        cands = sorted((a for a in by(kind) if a.segments >= 2), key=lambda a: (-a.segments, -a.active_sec, a.cast_id))
        if cands:
            vill = cands[0]
            vill.role, vill.reason = "villain", f"came back to it {vill.segments} times"
            break
    doms = by("domain")
    work = {a.cast_id: domain_matches(cfg.work_allowlist_domains, a.ref_key) for a in doms}
    utility = {a.cast_id for a in doms if domain_matches(UTILITY_DOMAINS, a.ref_key)}
    if not vill:
        cands = sorted((a for a in doms if work[a.cast_id] and a.cast_id not in utility and a.visits >= 3), key=lambda a: (-a.visits, -a.active_sec, a.cast_id))
        if cands:
            vill = cands[0]
            vill.role, vill.reason = "villain", f"{vill.visits} visits looking for answers"
    temp = sorted(
        (a for a in doms if not work[a.cast_id] and a.cast_id not in utility and (a.visits >= 2 or a.active_sec >= 600)),
        key=lambda a: (-a.visits, -a.active_sec, a.cast_id),
    )
    if temp:
        temp[0].role, temp[0].reason = "temptation", f"{temp[0].visits} visits"
    elif phone_apps and phone_apps[0].active_sec >= MIN_PLACE_APP_SEC:
        # no web temptation: the phone app that took the most time
        temp_app = phone_apps[0]
        temp_app.role, temp_app.reason = "temptation", f"{fmt_dur(temp_app.active_sec)} on the phone"
    for a in apps.values():
        if a.role != "extra":
            continue
        if (a.kind == "app" and a.active_sec >= MIN_PLACE_APP_SEC and a.ref_key.lower() != "applicationframehost.exe") or (
            a.kind == "project"
        ) or (a.kind == "file" and a.active_sec >= 1800) or (
            a.kind == "domain" and work[a.cast_id] and a.cast_id not in utility and a.visits >= 2
        ):
            a.role, a.reason = "place", "where the day happened"


def build_cast_day(con, cfg: Config, scrubber: Scrubber, d: date) -> StepResult:
    apps = collect_appearances(con, cfg, scrubber, d)
    assign_roles(cfg, apps)
    rows = [
        (d, a.cast_id, a.kind, a.ref_key, a.display_name, a.role, a.active_sec, a.visits, a.segments, a.first_utc, a.last_utc, a.reason)
        for a in sorted(apps.values(), key=lambda a: a.cast_id)
    ]
    con.execute("BEGIN")
    con.execute("DELETE FROM silver_cast_appearances WHERE story_date = ?", [d])
    if rows:
        con.executemany("INSERT INTO silver_cast_appearances VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    rebuild_dim_cast(con)
    con.execute("COMMIT")
    roles = Counter(a.role for a in apps.values())
    return StepResult(len(apps), len(rows), " ".join(f"{r}={roles.get(r, 0)}" for r in ROLE_ORDER))


def rebuild_dim_cast(con) -> None:
    """dim_cast_member from every day's appearances: appearances = distinct days,
    role = the most recent day's role other than 'extra' (else 'extra')."""
    con.execute("DELETE FROM dim_cast_member")
    con.execute(
        """
        INSERT INTO dim_cast_member
        WITH a AS (SELECT * FROM silver_cast_appearances),
        latest AS (
            SELECT cast_id, arg_max(display_name, story_date) AS display_name, arg_max(kind, story_date) AS kind,
                   arg_max(ref_key, story_date) AS ref_key
            FROM a GROUP BY cast_id),
        latest_role AS (
            SELECT cast_id, arg_max(role, story_date) AS role FROM a WHERE role <> 'extra' GROUP BY cast_id),
        rc AS (
            SELECT cast_id, to_json(map(list(role ORDER BY role), list(n ORDER BY role))) AS role_counts
            FROM (SELECT cast_id, role, count(*) AS n FROM a GROUP BY 1, 2) GROUP BY cast_id)
        SELECT l.cast_id, l.kind, l.ref_key, l.display_name, coalesce(r.role, 'extra'),
               count(DISTINCT a.story_date)::INTEGER, min(a.story_date), max(a.story_date), rc.role_counts::VARCHAR
        FROM a JOIN latest l USING (cast_id) LEFT JOIN latest_role r USING (cast_id) LEFT JOIN rc USING (cast_id)
        GROUP BY l.cast_id, l.kind, l.ref_key, l.display_name, r.role, rc.role_counts
        """
    )


# ------------------------------------------------------------- beats -------

SPIRAL_MAX_SEG = timedelta(minutes=5)
SPIRAL_MAX_GAP = timedelta(minutes=2)
SPIRAL_MIN_SWITCHES = 6
SPIRAL_MIN_SPAN = timedelta(minutes=15)
INTERLUDE_MIN = timedelta(minutes=15)
WAKING_START_H, WAKING_END_H = 6, 23
LATE_HOUR = 23
BREAKTHROUGH_TURN_TOLERANCE = timedelta(minutes=1)
BEAT_TYPES = ["setup", "spiral", "interlude", "turn", "breakthrough", "post_credits"]
# 0.18: a day is not only its six strongest moments. Further focus arcs, away gaps and
# rabbit holes become extra chapters (beat_id D-turn-2 ...), strongest first, up to MAX_BEATS.
MAX_BEATS = 10
EXTRA_ARC_MIN = timedelta(minutes=25)  # active time of a focus arc worth its own chapter
EXTRA_GAP_MIN = timedelta(minutes=20)  # a second away stretch worth its own chapter


@dataclass
class Beat:
    beat_type: str
    start: datetime
    end: datetime
    receipts: dict
    evidence: str
    strength: int
    duration_sec: int = 0
    apps: list = field(default_factory=list)
    titles: list = field(default_factory=list)
    cast_ids: list = field(default_factory=list)
    extra: bool = False  # a further chapter of a type the day already has (beat_id gets -2, -3, ...)


def _ov(s, e, a, b) -> int:
    return max(0, int((min(e, b) - max(s, a)).total_seconds()))


def _union_sec(spans, a, b) -> int:
    """Seconds covered by any of `spans` inside [a, b] (PC and phone may overlap)."""
    total, cur_s, cur_e = 0, None, None
    for s, e in sorted((max(s, a), min(e, b)) for s, e in spans if min(e, b) > max(s, a)):
        if cur_e is None or s > cur_e:
            if cur_e is not None:
                total += int((cur_e - cur_s).total_seconds())
            cur_s, cur_e = s, e
        else:
            cur_e = max(cur_e, e)
    if cur_e is not None:
        total += int((cur_e - cur_s).total_seconds())
    return total


def build_story_beats(con, cfg: Config, d: date) -> StepResult:
    tz = cfg.clock.tz
    day_start, day_end = cfg.clock.bounds(d)

    def hm(t: datetime) -> str:
        return tz.to_local(t).strftime("%H:%M")

    tl = _timeline(con, d)
    android.load_labels(con)
    ptl = [r for r in _timeline(con, d, PHONE_SQL) if r[5] == "active" and r[3]]  # phone sessions
    present = [r for r in tl if r[5] in ("active", "passive")]
    active = [r for r in tl if r[5] == "active"]
    arcs = con.execute(
        "SELECT arc_id, start_utc, end_utc, primary_app, switch_count, active_sec, segment_count FROM silver_focus_arcs "
        "WHERE story_date = ? ORDER BY start_utc",
        [d],
    ).fetchall()
    beats: list[Beat] = []

    def base(s, e) -> dict:
        return {"start": hm(s), "end": hm(e), "duration": fmt_dur((e - s).total_seconds()), "duration_min": minutes((e - s).total_seconds())}

    # setup: first focus arc
    if arcs:
        a = arcs[0]
        r = base(a[1], a[2]) | {
            "primary_app": app_name(a[3]),
            "active": fmt_dur(a[5]),
            "active_min": minutes(a[5]),
            "app_switches": int(a[4]),
            "segments": int(a[6]),
        }
        beats.append(Beat("setup", a[1], a[2], r, a[0], 20, a[5]))

    # spiral: rabbit-hole chain, else the longest high-switch low-progress stretch
    wins = browser_windows(con, d)
    scrub = Scrubber(cfg.internal_hostnames)  # scrubbed like every other host that reaches gold or the narrator
    holes_raw = [
        h
        for h in con.execute(
            "SELECT chain_id, rabbit_hole_start_utc, end_utc, page_count, distinct_domains, top_domains FROM silver_browse_chains "
            "WHERE story_date = ? AND is_rabbit_hole ORDER BY page_count DESC, start_utc",
            [d],
        ).fetchall()
        # only a rabbit hole the screen saw: Chrome in front for >= 1 min inside it
        if sum(_ov(a, b, h[1], max(h[2], h[1] + timedelta(minutes=1))) for a, b in wins) >= MIN_TRACKED_SPIRAL.total_seconds()
    ]

    def clip_hole(h):
        """Clip to the part of the chain the screen saw and count only those pages."""
        cid, s, e, _pages, _ndom, _top = h
        e = max(e, s + timedelta(minutes=1))
        seen = [(max(a, s), min(b, e)) for a, b in wins if min(b, e) > max(a, s)]
        s, e = seen[0][0], seen[-1][1]
        vis = con.execute(
            "SELECT visit_utc, domain FROM bronze_chrome_visits WHERE story_date = ? AND visit_utc BETWEEN ? AND ? ORDER BY visit_utc",
            [d, s - VISIT_SLACK, e + VISIT_SLACK],
        ).fetchall()
        pages, ndom = len(vis), len({v[1] for v in vis})
        top = [x for x in (scrub.scrub_host(dm) for dm, _ in Counter(v[1] for v in vis).most_common(8)) if x and not x.startswith("[")][:5]
        return (cid, s, e, pages, ndom, top) if pages >= 5 and ndom >= 3 else None

    hole = clip_hole(holes_raw[0]) if holes_raw else None
    if hole:
        cid, s, e, pages, ndom, top = hole
        r = base(s, e) | {"pages": int(pages), "sites": int(ndom), "top_sites": top}
        chrome_sec = sum(_ov(x[1], x[2], s, e) for x in present if (x[3] or "").lower() in ("chrome.exe",))
        if chrome_sec:
            r["chrome_time"] = fmt_dur(chrome_sec)
        beats.append(Beat("spiral", s, e, r, cid, 80 + int(pages), int((e - s).total_seconds())))
    else:
        best = None
        run: list = []

        def close(run):
            nonlocal best
            if len(run) < 2:
                return
            sw = sum(1 for i in range(1, len(run)) if (run[i][3] or "").lower() != (run[i - 1][3] or "").lower())
            span = run[-1][2] - run[0][1]
            if sw >= SPIRAL_MIN_SWITCHES and span >= SPIRAL_MIN_SPAN and (best is None or span > best[2] - best[1]):
                best = (run, run[0][1], run[-1][2], sw)

        for x in active:
            short = (x[2] - x[1]) < SPIRAL_MAX_SEG
            if short and run and x[1] - run[-1][2] <= SPIRAL_MAX_GAP:
                run.append(x)
            else:
                close(run)
                run = [x] if short else []
        close(run)
        if best:
            run, s, e, sw = best
            longest = max(int((x[2] - x[1]).total_seconds()) for x in run)
            r = base(s, e) | {
                "app_switches": sw,
                "apps_involved": len({(x[3] or "").lower() for x in run}),
                "longest_stay": fmt_dur(longest),
                "longest_stay_min": minutes(longest),
            }
            beats.append(Beat("spiral", s, e, r, "switching", 70, int((e - s).total_seconds())))

    # spiral from the phone: an evening binge (sessions <= 3 min apart, >= 30 min of
    # phone time before 23:00) when the PC had no spiral
    late_start = tz.from_local(datetime.combine(d, datetime.min.time()) + timedelta(hours=LATE_HOUR))
    if ptl and not any(b.beat_type == "spiral" for b in beats):
        runs: list[list] = []
        for x in ptl:
            if runs and x[1] - max(y[2] for y in runs[-1]) <= PHONE_GAP:
                runs[-1].append(x)
            else:
                runs.append([x])
        best = None
        for run in runs:
            s, e = run[0][1], min(max(y[2] for y in run), late_start)
            if e <= s:
                continue
            sec = sum(_ov(y[1], y[2], s, e) for y in run)
            if sec >= PHONE_BINGE_MIN.total_seconds() and (best is None or sec > best[3]):
                best = (run, s, e, sec)
        if best:
            run, s, e, sec = best
            per: Counter = Counter()
            for y in run:
                per[y[3]] += _ov(y[1], y[2], s, e)
            hops = sum(1 for i in range(1, len(run)) if run[i][3] != run[i - 1][3])
            r = base(s, e) | {
                "device": "phone",
                "phone_time": fmt_dur(sec),
                "phone_time_min": minutes(sec),
                "apps_involved": len([a for a, v in per.items() if v]),
                "app_hops": hops,
                "top_phone_apps": [app_name(a) for a, v in per.most_common(3) if v],
            }
            beats.append(Beat("spiral", s, e, r, "phone", 65 + minutes(sec) // 15, int(sec)))

    # interlude: longest away gap (>= 15 min) between first and last presence, starting in waking hours
    if present:
        merged: list[list] = []
        for x in present:
            if merged and x[1] <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], x[2])
            else:
                merged.append([x[1], x[2], x[3]])
        best = None
        gaps = []
        for i in range(1, len(merged)):
            s, e = merged[i - 1][1], merged[i][0]
            h = tz.to_local(s).hour
            if e - s >= INTERLUDE_MIN and WAKING_START_H <= h < WAKING_END_H:
                gaps.append((s, e, merged[i - 1][2], merged[i][2]))
                if best is None or e - s > best[1] - best[0]:
                    best = gaps[-1]

        def interlude(s, e, before, after) -> tuple[dict, int]:
            idle = sum(_ov(x[1], x[2], s, e) for x in tl if x[5] == "idle")
            locked = sum(_ov(x[1], x[2], s, e) for x in tl if x[5] == "locked")
            nodata = int((e - s).total_seconds()) - idle - locked
            r = base(s, e) | {"last_app_before": app_name(before), "first_app_after": app_name(after)}
            if idle:
                r["idle"] = fmt_dur(idle)
            if locked:
                r["locked"] = fmt_dur(locked)
            if nodata > 60:
                r["asleep_or_off"] = fmt_dur(nodata)
            # what the phone did while the PC was away
            per_ph: Counter = Counter()
            for x in ptl:
                per_ph[x[3]] += _ov(x[1], x[2], s, e)
            psec = sum(per_ph.values())
            if psec >= 60:
                r["phone_during"] = fmt_dur(psec)
                r["phone_during_min"] = minutes(psec)
                r["phone_apps"] = [app_name(a) for a, v in per_ph.most_common(3) if v]
            return r, 30 + min(minutes((e - s).total_seconds()) // 30, 20)

        if best:
            r, strength = interlude(*best)
            beats.append(Beat("interlude", best[0], best[1], r, "gap", strength, int((best[1] - best[0]).total_seconds())))

    # turn: start of the longest focus arc (if it is not the first arc)
    longest = max(arcs, key=lambda a: (a[5], -a[1].timestamp())) if arcs else None
    turn_start = None
    if longest and len(arcs) >= 2 and longest[0] != arcs[0][0]:
        a = longest
        r = base(a[1], a[2]) | {
            "primary_app": app_name(a[3]),
            "active": fmt_dur(a[5]),
            "active_min": minutes(a[5]),
            "app_switches": int(a[4]),
        }
        beats.append(Beat("turn", a[1], a[2], r, a[0], 50 + minutes(a[5]) // 30, a[5]))
        turn_start = a[1]

    # breakthrough: first new file name today (never seen on an earlier day), else end of the peak arc
    prior = {
        r[0]
        for r in con.execute("SELECT DISTINCT lower(ref_key) FROM silver_cast_appearances WHERE kind = 'file' AND story_date < ?", [d]).fetchall()
    }
    first_start = active[0][1] if active else None
    new_file = None
    seen_today: set[str] = set()
    for x in active:
        for f in files_in(x[4]):
            if f.lower() in seen_today:
                continue
            seen_today.add(f.lower())
            if f.lower() in prior or x[1] <= first_start:
                continue
            if turn_start is not None and abs(x[1] - turn_start) <= BREAKTHROUGH_TURN_TOLERANCE:
                continue
            new_file = (f, x)
            break
        if new_file:
            break
    if new_file:
        f, x = new_file
        segs = [y for y in active if f.lower() in [z.lower() for z in files_in(y[4])]]
        sec = sum(y[6] for y in segs)
        r = base(x[1], segs[-1][2]) | {"new_file": f, "app": app_name(x[3]), "time_on_file": fmt_dur(sec), "time_on_file_min": minutes(sec)}
        beats.append(Beat("breakthrough", x[1], segs[-1][2], r, "new_file", 90, sec))
    elif longest:
        a = longest
        r = {"start": hm(a[2]), "end": hm(a[2]), "peak_arc_start": hm(a[1]), "peak_arc_end": hm(a[2]), "primary_app": app_name(a[3]),
             "peak_arc_active": fmt_dur(a[5]), "peak_arc_active_min": minutes(a[5])}
        beats.append(Beat("breakthrough", a[2], a[2], r, a[0], 60, 0))

    # post-credits: activity after 23:00 local, on the PC or the phone
    late_pc = [x for x in present if x[2] > late_start and x[1] < day_end]
    late_ph = [x for x in ptl if x[2] > late_start and x[1] < day_end]
    late = sorted(late_pc + late_ph, key=lambda x: x[1])
    firsts = [x[1] for x in present[:1] + ptl[:1]]
    # a post-credits scene needs a show before it: skip when the whole day started after 23:00
    if late and firsts and min(firsts) < late_start:
        s = max(late[0][1], late_start)
        e = min(max(x[2] for x in late), day_end)
        sec = _union_sec([(x[1], x[2]) for x in late], late_start, day_end)
        r = base(s, e) | {"after_23_time": fmt_dur(sec), "after_23_min": minutes(sec), "last_activity": hm(e)}
        if late_ph:
            psec = sum(_ov(x[1], x[2], late_start, day_end) for x in late_ph)
            r["phone_after_23"] = fmt_dur(psec)
            r["phone_after_23_min"] = minutes(psec)
        beats.append(Beat("post_credits", s, e, r, "late" if late_pc else "late_phone", 40 + minutes(sec) // 15, sec))

    # 0.18 extra chapters: more of what the day held, never more than MAX_BEATS in all
    extra: list[Beat] = []
    taken = {b.evidence for b in beats} | ({arcs[0][0], longest[0]} if arcs else set())
    for a in arcs:
        if a[0] not in taken and a[5] >= EXTRA_ARC_MIN.total_seconds():
            r = base(a[1], a[2]) | {"primary_app": app_name(a[3]), "active": fmt_dur(a[5]), "active_min": minutes(a[5]), "app_switches": int(a[4])}
            extra.append(Beat("turn", a[1], a[2], r, a[0], 40 + minutes(a[5]) // 30, a[5], extra=True))
    for g in gaps if present else []:
        if best and g[0] == best[0]:
            continue
        if g[1] - g[0] >= EXTRA_GAP_MIN:
            r, strength = interlude(*g)
            extra.append(Beat("interlude", g[0], g[1], r, "gap", min(strength, 39), int((g[1] - g[0]).total_seconds()), extra=True))
    for h in holes_raw[1:]:
        c = clip_hole(h)
        if c and not any(_ov(c[1], c[2], b.start, b.end) for b in beats if b.beat_type == "spiral"):
            cid, s, e, pages, ndom, top = c
            r = base(s, e) | {"pages": int(pages), "sites": int(ndom), "top_sites": top}
            extra.append(Beat("spiral", s, e, r, cid, min(79, 55 + int(pages)), int((e - s).total_seconds()), extra=True))
    extra.sort(key=lambda b: (-b.strength, b.start))
    beats += extra[: max(0, MAX_BEATS - len(beats))]

    # enrich: apps, titles and cast in each beat window
    cast_rows = con.execute("SELECT cast_id, kind, ref_key FROM silver_cast_appearances WHERE story_date = ?", [d]).fetchall()
    visits = con.execute("SELECT visit_utc, domain FROM bronze_chrome_visits WHERE story_date = ?", [d]).fetchall()
    for b in beats:
        s, e = b.start, b.end if b.end > b.start else b.start + timedelta(minutes=1)
        if b.beat_type == "breakthrough" and b.end == b.start:
            s, e = b.start - timedelta(minutes=15), b.start
        per_app: Counter = Counter()  # (on_phone, app_key) -> seconds
        per_title: Counter = Counter()
        ids: list[str] = []
        for x in ptl:
            ov = _ov(x[1], x[2], s, e)
            if ov:
                per_app[(True, x[3])] += ov
        for x in present:
            ov = _ov(x[1], x[2], s, e)
            if not ov:
                continue
            per_app[(False, x[3])] += ov
            t = clean_title(x[4])
            if t:
                per_title[t] += ov
            for f in files_in(x[4]):
                ids.append(cast_id("file", f))
            p = project_in(x[4])
            if p:
                ids.append(cast_id("project", p))
        for vt, dom in visits:
            if s <= vt <= e and dom:
                ids.append(cast_id("domain", dom))
        ids += [cast_id("app", a) for (_ph, a), _ in per_app.most_common() if a]
        known = {r[0] for r in cast_rows}
        b.apps = [phone_label(a) if ph else app_name(a) for (ph, a), _ in per_app.most_common(3) if a]
        b.titles = [t for t, _ in per_title.most_common(3)]
        b.cast_ids = list(dict.fromkeys(i for i in ids if i in known))
        if b.apps:
            b.receipts.setdefault("apps", b.apps)

    ids: dict[int, str] = {}
    nth: Counter = Counter()
    for b in sorted(beats, key=lambda b: (b.extra, b.start)):  # the day's own beats keep the plain id
        nth[b.beat_type] += 1
        ids[id(b)] = f"{d.isoformat()}-{b.beat_type}" + (f"-{nth[b.beat_type]}" if nth[b.beat_type] > 1 else "")
    beats.sort(key=lambda b: (b.start, b.end, BEAT_TYPES.index(b.beat_type)))
    rows = []
    for i, b in enumerate(beats, 1):
        rows.append(
            (
                ids[id(b)],
                d,
                b.beat_type,
                i,
                b.start,
                b.end,
                int(b.duration_sec),
                hm(b.start),
                hm(b.end),
                json.dumps(b.apps),
                json.dumps(b.titles, ensure_ascii=False),
                json.dumps(b.receipts, ensure_ascii=False),
                json.dumps(b.cast_ids),
                b.evidence,
                int(b.strength),
            )
        )
    con.execute("BEGIN")
    con.execute("DELETE FROM silver_story_beats WHERE story_date = ?", [d])
    if rows:
        con.executemany("INSERT INTO silver_story_beats VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.execute("COMMIT")
    return StepResult(len(tl), len(rows), " ".join(b.beat_type for b in beats) or "no beats")


def load_beats(con, d: date, window=None) -> list[dict]:
    """The day's beats; with a `window` (parts.Window) only the ones that start inside it."""
    win = " AND start_utc >= ? AND start_utc < ?" if window else ""
    rows = con.execute(
        "SELECT beat_id, beat_type, seq, start_local, end_local, duration_sec, apps, titles, receipts, cast_ids, strength "
        f"FROM silver_story_beats WHERE story_date = ?{win} ORDER BY seq",
        [d, *([window.start, window.end] if window else [])],
    ).fetchall()
    return [
        {
            "beat_id": r[0],
            "type": r[1],
            "seq": r[2],
            "start": r[3],
            "end": r[4],
            "duration_sec": r[5],
            "apps": json.loads(r[6]),
            "titles": json.loads(r[7]),
            "receipts": json.loads(r[8]),
            "cast_ids": json.loads(r[9]),
            "strength": r[10],
        }
        for r in rows
    ]


def load_cast(con, d: date) -> list[dict]:
    """Cast for day D: today's appearances joined with the cross-episode dim.
    Appearance counts only include days up to D, so backfills stay honest."""
    rows = con.execute(
        """
        SELECT a.cast_id, a.kind, a.display_name, a.role, a.active_sec, a.visits, a.segments, a.reason,
               (SELECT count(DISTINCT story_date) FROM silver_cast_appearances x WHERE x.cast_id = a.cast_id AND x.story_date <= ?) AS apps_to_date,
               (SELECT min(story_date) FROM silver_cast_appearances x WHERE x.cast_id = a.cast_id) AS first_seen,
               (SELECT count(*) FROM silver_cast_appearances x WHERE x.cast_id = a.cast_id AND x.story_date <= ? AND x.role = a.role) AS same_role
        FROM silver_cast_appearances a WHERE a.story_date = ?
        ORDER BY CASE a.role WHEN 'villain' THEN 0 WHEN 'temptation' THEN 1 WHEN 'sidekick' THEN 2 WHEN 'place' THEN 3 ELSE 4 END,
                 a.active_sec DESC, a.visits DESC, a.cast_id
        """,
        [d, d, d],
    ).fetchall()
    out = []
    for cid, kind, name, role, sec, visits, segs, reason, n, first, same in rows:
        item = {
            "cast_id": cid,
            "name": name,
            "kind": kind,
            "role": role,
            "appearances": int(n),
            "first_seen": first.isoformat() if first else None,
            "today": {},
        }
        if role != "extra":
            item["episodes_in_this_role"] = int(same)
        if sec:
            item["today"]["time"] = fmt_dur(sec)
        if visits:
            item["today"]["visits"] = int(visits)
        if kind in ("file", "project") and segs:
            item["today"]["returns"] = int(segs)
        if reason:
            item["why"] = reason
        if kind == "app" and android.is_package(cid.split(":", 1)[1]):
            item["device"] = "phone"
        out.append(item)
    return out
