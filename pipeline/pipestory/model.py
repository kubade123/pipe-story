"""Silver, gold, dims and data-quality steps. Every step replaces the whole
`story_date` partition it owns (DATA_MODEL §6 rule 2)."""

from __future__ import annotations

import json
import re
import socket
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from .config import Config
from .db import insert_rows
from .ingest import StepResult, now_utc
from .patterns import app_matches, domain_matches
from .scrub import Scrubber
from .sources import android
from .sources.android import PC_SQL

FOCUS_GAP = timedelta(minutes=10)
CHAIN_GAP = timedelta(minutes=15)
RABBIT_WINDOW = timedelta(minutes=15)
ATTRIB_WINDOW = timedelta(minutes=2)
MAX_ACTIVE_SEGMENT = timedelta(hours=4)
COVERAGE_TARGET = 95.0
UNRESOLVED_APPS = {"applicationframehost.exe"}
CHROME_APPS = {"chrome.exe"}
CHROME_SUFFIX = re.compile(r"\s+-\s+Google Chrome(\s+-\s+.*)?$")


def _replace(con, table: str, d: date, cols: int, rows: list[tuple]) -> None:
    con.execute("BEGIN")
    con.execute(f"DELETE FROM {table} WHERE story_date = ?", [d])
    if rows:
        if len(rows[0]) != cols:
            raise ValueError(f"{table}: expected {cols} values per row")
        insert_rows(con, table, rows)
    con.execute("COMMIT")


def _secs(a: datetime, b: datetime) -> int:
    return int(round((b - a).total_seconds()))


# ----------------------------------------------------------------- dims ----


def build_dims(con, cfg: Config, device_id: str) -> StepResult:
    devices = {r[0] for r in con.execute("SELECT DISTINCT device_id FROM bronze_window_segments").fetchall()}
    devices.add(device_id)
    host = socket.gethostname()
    dev_rows = [
        (dv, "android" if android.is_phone(dv) else "windows", host if dv == device_id else None) for dv in sorted(x for x in devices if x)
    ]
    android.load_labels(con)
    apps = {r[0] for r in con.execute("SELECT DISTINCT app_key FROM bronze_window_segments WHERE app_key IS NOT NULL").fetchall()}
    apps |= set(cfg.passive_apps) | set(cfg.app_categories)
    seen: dict[str, str] = {}
    for a in sorted(apps):
        seen.setdefault(a.lower(), a)
    cats = {k.lower(): v for k, v in cfg.app_categories.items()}
    app_rows = [
        (
            a,
            android.display_name(a) if android.is_package(a) else re.sub(r"\.exe$", "", a, flags=re.I),
            cats.get(a.lower()) or ("phone" if android.is_package(a) else None),
            app_matches(cfg.passive_apps, a),
        )
        for a in sorted(seen.values())
    ]
    doms = {r[0] for r in con.execute("SELECT DISTINCT domain FROM bronze_chrome_visits WHERE domain IS NOT NULL").fetchall()}
    doms |= {p.lower() for p in cfg.work_allowlist_domains if "*" not in p and "?" not in p}
    doms |= {k.lower() for k in cfg.domain_categories}
    dcats = {k.lower(): v for k, v in cfg.domain_categories.items()}
    dom_rows = []
    for dm in sorted(doms):
        work = domain_matches(cfg.work_allowlist_domains, dm)
        dom_rows.append((dm, dcats.get(dm) or ("work" if work else None), work))
    con.execute("BEGIN")
    for t in ("dim_device", "dim_app", "dim_domain"):
        con.execute(f"DELETE FROM {t}")
    insert_rows(con, "dim_device", dev_rows)
    if app_rows:
        insert_rows(con, "dim_app", app_rows)
    if dom_rows:
        insert_rows(con, "dim_domain", dom_rows)
    con.execute("COMMIT")
    return StepResult(0, len(dev_rows) + len(app_rows) + len(dom_rows), f"devices={len(dev_rows)} apps={len(app_rows)} domains={len(dom_rows)}")


# --------------------------------------------------------------- silver ----


def build_timeline(con, cfg: Config, scrubber: Scrubber, d: date) -> StepResult:
    """Clamp to the story day, remove overlaps per device, scrub titles. Sleep
    gaps stay gaps: segments are never stretched to fill them."""
    start, end = cfg.clock.bounds(d)
    rows = con.execute(
        "SELECT segment_id, device_id, start_utc, end_utc, app_key, window_title, state "
        "FROM bronze_window_segments WHERE story_date = ? ORDER BY device_id, start_utc, end_utc, segment_id",
        [d],
    ).fetchall()
    out = []
    trimmed = 0
    last_end: dict[str, datetime] = {}
    for sid, dev, s, e, app, title, state in rows:
        s2, e2 = max(s, start), min(e, end)
        prev = last_end.get(dev)
        if prev and s2 < prev:
            s2 = prev
            trimmed += 1
        if e2 <= s2:
            continue
        last_end[dev] = e2
        out.append((sid, d, dev, s2, e2, app, scrubber.scrub_text(title), state, _secs(s2, e2)))
    _replace(con, "silver_activity_timeline", d, 9, out)
    return StepResult(len(rows), len(out), f"overlaps_trimmed={trimmed}", extra={"overlaps_trimmed": trimmed})


def build_tab_attribution(con, cfg: Config, scrubber: Scrubber, d: date) -> StepResult:
    """Chrome segments -> the visit in front: exact title match (latest visit up
    to 2 min after the segment ends), else the nearest visit within ±2 min of
    the segment start."""
    segs = con.execute(
        "SELECT t.segment_id, t.start_utc, t.end_utc, b.window_title FROM silver_activity_timeline t "
        "JOIN bronze_window_segments b USING (segment_id) "
        "WHERE t.story_date = ? AND lower(t.app_key) IN ('chrome.exe') AND t.state IN ('active','passive') ORDER BY t.start_utc",
        [d],
    ).fetchall()
    visits = con.execute(
        "SELECT visit_id, visit_utc, domain, url, page_title FROM bronze_chrome_visits WHERE story_date = ? ORDER BY visit_utc", [d]
    ).fetchall()
    by_title: dict[str, list] = defaultdict(list)
    for v in visits:
        if v[4]:
            by_title[v[4].strip().lower()].append(v)
    out = []
    counts = Counter()
    for sid, s, e, title in segs:
        match, kind = None, "unmatched"
        t = CHROME_SUFFIX.sub("", title or "").strip().lower()
        cands = [v for v in by_title.get(t, []) if v[1] <= e + ATTRIB_WINDOW] if t else []
        if cands:
            match, kind = cands[-1], "title"
        else:
            near = [v for v in visits if abs(v[1] - s) <= ATTRIB_WINDOW]
            if near:
                match, kind = min(near, key=lambda v: (abs(v[1] - s), v[0])), "nearest"
        counts[kind] += 1
        if match:
            out.append((sid, d, match[0], scrubber.scrub_host(match[2]), scrubber.scrub_url(match[3]), kind))
        else:
            out.append((sid, d, None, None, None, kind))
    _replace(con, "silver_tab_attribution", d, 6, out)
    return StepResult(len(segs), len(out), " ".join(f"{k}={v}" for k, v in sorted(counts.items())))


def build_focus_arcs(con, d: date) -> StepResult:
    """Runs of active segments where the time between them stays under 10 min."""
    rows = con.execute(
        "SELECT device_id, start_utc, end_utc, app_key, duration_sec FROM silver_activity_timeline "
        f"WHERE story_date = ? AND state = 'active' AND {PC_SQL} ORDER BY device_id, start_utc",
        [d],
    ).fetchall()
    arcs: list[list] = []
    for dev, s, e, app, dur in rows:
        if arcs and arcs[-1][0] == dev and s - arcs[-1][2] < FOCUS_GAP:
            a = arcs[-1]
            a[2] = max(a[2], e)
            if (app or "").lower() != (a[5] or "").lower():
                a[4] += 1
            a[5] = app
            a[6][app] += dur
            a[7] += 1
        else:
            arcs.append([dev, s, e, None, 0, app, Counter({app: dur}), 1])
    out = []
    for i, (dev, s, e, _, switches, _, per_app, n) in enumerate(arcs, 1):
        primary = max(per_app.items(), key=lambda kv: (kv[1], kv[0] or ""))[0]
        out.append((f"{d.isoformat()}-a{i:03d}", d, dev, s, e, primary, switches, sum(per_app.values()), n))
    _replace(con, "silver_focus_arcs", d, 9, out)
    return StepResult(len(rows), len(out))


def build_browse_chains(con, cfg: Config, scrubber: Scrubber, d: date) -> StepResult:
    """Visit sequences with no gap over 15 min. Rabbit hole: some 15-min window
    with >= 5 pages, >= 3 distinct domains and <= 50% of pages on the work
    allowlist."""
    visits = con.execute("SELECT visit_utc, domain FROM bronze_chrome_visits WHERE story_date = ? ORDER BY visit_utc, visit_id", [d]).fetchall()
    chains: list[list] = []
    for v in visits:
        if chains and v[0] - chains[-1][-1][0] <= CHAIN_GAP:
            chains[-1].append(v)
        else:
            chains.append([v])
    out = []
    holes = 0
    for i, ch in enumerate(chains, 1):
        doms = [x[1] for x in ch]
        is_work = [domain_matches(cfg.work_allowlist_domains, x) for x in doms]
        hole_start = None
        for j in range(len(ch)):
            k = j
            while k + 1 < len(ch) and ch[k + 1][0] - ch[j][0] <= RABBIT_WINDOW:
                k += 1
            win = range(j, k + 1)
            if len(win) >= 5 and len({doms[x] for x in win}) >= 3 and sum(is_work[x] for x in win) <= 0.5 * len(win):
                hole_start = ch[j][0]
                break
        holes += hole_start is not None
        top = [scrubber.scrub_host(dm) for dm, _ in Counter(doms).most_common(5)]
        out.append(
            (
                f"{d.isoformat()}-c{i:03d}",
                d,
                ch[0][0],
                ch[-1][0],
                len(ch),
                len(set(doms)),
                round(100.0 * sum(is_work) / len(ch), 1),
                hole_start is not None,
                hole_start,
                json.dumps(top),
            )
        )
    _replace(con, "silver_browse_chains", d, 10, out)
    return StepResult(len(visits), len(out), f"rabbit_holes={holes}")


# ----------------------------------------------------------------- gold ----


def _overlap(s: datetime, e: datetime, a: datetime, b: datetime) -> int:
    return max(0, _secs(max(s, a), min(e, b)))


def build_app_usage(con, cfg: Config, d: date) -> StepResult:
    clock = cfg.clock
    _, day_end = clock.bounds(d)
    late_start = clock.tz.from_local(datetime.combine(d, datetime.min.time()) + timedelta(hours=23))
    rows = con.execute(
        "SELECT device_id, app_key, state, start_utc, end_utc, duration_sec FROM silver_activity_timeline "
        "WHERE story_date = ? AND app_key IS NOT NULL",
        [d],
    ).fetchall()
    agg: dict[tuple, list[int]] = defaultdict(lambda: [0, 0, 0, 0, 0])
    for dev, app, state, s, e, dur in rows:
        a = agg[(dev, app)]
        if state == "active":
            a[0] += dur
        elif state == "passive":
            a[1] += dur
        elif state == "idle":
            a[2] += dur
        if state in ("active", "passive"):
            a[3] += _overlap(s, e, late_start, day_end)
        a[4] += 1
    out = [(d, dev, app, *v) for (dev, app), v in sorted(agg.items())]
    _replace(con, "fct_app_usage_daily", d, 8, out)
    return StepResult(len(rows), len(out))


def build_hourly(con, cfg: Config, d: date) -> StepResult:
    clock = cfg.clock
    day_start_local = datetime.combine(d, clock.day_start)
    hours = []
    for h in range(24):
        ls = day_start_local + timedelta(hours=h)
        hours.append((ls.hour, clock.tz.from_local(ls), clock.tz.from_local(ls + timedelta(hours=1))))
    rows = con.execute(
        "SELECT device_id, app_key, state, start_utc, end_utc FROM silver_activity_timeline WHERE story_date = ? ORDER BY device_id, start_utc",
        [d],
    ).fetchall()
    agg: dict[tuple, list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    prev_app: dict[str, str | None] = {}
    for dev, app, state, s, e in rows:
        for lh, a, b in hours:
            ov = _overlap(s, e, a, b)
            if not ov:
                continue
            k = agg[(dev, lh)]
            if state == "active":
                k[0] += ov
            elif state == "passive":
                k[1] += ov
            elif state == "idle":
                k[2] += ov
        if state == "active":
            if dev in prev_app and (prev_app[dev] or "").lower() != (app or "").lower():
                for lh, a, b in hours:
                    if a <= s < b:
                        agg[(dev, lh)][3] += 1
            prev_app[dev] = app
    out = [(d, dev, lh, *v) for (dev, lh), v in sorted(agg.items())]
    _replace(con, "fct_activity_hourly", d, 7, out)
    return StepResult(len(rows), len(out))


def coverage(con, d: date) -> tuple[float | None, int, int]:
    """Share of unlocked screen time (active + idle + passive) attributed to a
    named app. Locked and paused time are excluded."""
    unlocked, attributed = con.execute(
        "SELECT coalesce(sum(duration_sec),0), coalesce(sum(duration_sec) FILTER (WHERE app_key IS NOT NULL AND lower(app_key) NOT IN "
        f"('applicationframehost.exe')),0) FROM silver_activity_timeline WHERE story_date = ? AND state IN ('active','idle','passive') AND {PC_SQL}",
        [d],
    ).fetchone()
    pct = round(100.0 * attributed / unlocked, 2) if unlocked else None
    return pct, int(unlocked), int(attributed)


def data_quality(con, run_id: str, d: date, bronze_overlaps: int) -> StepResult:
    checks = []
    pct, unlocked, attributed = coverage(con, d)
    if pct is None:
        checks.append(("coverage_vs_unlocked_time", "skip", None, COVERAGE_TARGET, "no unlocked screen time recorded"))
    else:
        checks.append(
            (
                "coverage_vs_unlocked_time",
                "pass" if pct >= COVERAGE_TARGET else "fail",
                pct,
                COVERAGE_TARGET,
                f"{attributed}s of {unlocked}s unlocked time attributed to a named app",
            )
        )
    overlaps = con.execute(
        "SELECT count(*) FROM (SELECT start_utc, lag(end_utc) OVER (PARTITION BY device_id ORDER BY start_utc, end_utc) AS prev_end "
        "FROM silver_activity_timeline WHERE story_date = ?) WHERE prev_end > start_utc",
        [d],
    ).fetchone()[0]
    checks.append(
        (
            "no_overlapping_segments",
            "pass" if overlaps == 0 else "fail",
            float(overlaps),
            0.0,
            f"{overlaps} overlapping pairs in silver; {bronze_overlaps} trimmed from bronze",
        )
    )
    long_ = con.execute(
        "SELECT count(*), coalesce(max(duration_sec),0) FROM silver_activity_timeline WHERE story_date = ? AND state = 'active' AND duration_sec > ?",
        [d, int(MAX_ACTIVE_SEGMENT.total_seconds())],
    ).fetchone()
    checks.append(
        (
            "no_active_segment_over_4h",
            "pass" if long_[0] == 0 else "fail",
            float(long_[0]),
            0.0,
            f"{long_[0]} active segment(s) longer than 4 h (longest {long_[1]}s)",
        )
    )
    nseg = con.execute("SELECT count(*) FROM silver_activity_timeline WHERE story_date = ?", [d]).fetchone()[0]
    checks.append(("timeline_has_rows", "pass" if nseg else "warn", float(nseg), 1.0, f"{nseg} timeline segment(s)"))
    ts = now_utc()
    con.execute("BEGIN")
    con.execute("DELETE FROM ops_data_quality WHERE run_id = ? AND story_date = ?", [run_id, d])
    con.executemany("INSERT INTO ops_data_quality VALUES (?,?,?,?,?,?,?,?)", [(run_id, d, *c, ts) for c in checks])
    con.execute("COMMIT")
    failed = [c[0] for c in checks if c[1] == "fail"]
    return StepResult(nseg, len(checks), "failed: " + ",".join(failed) if failed else "all checks passed", "warn" if failed else "ok")


def _local(cfg: Config, t: datetime | None) -> str | None:
    return cfg.clock.tz.to_local(t).strftime("%H:%M") if t else None


def day_strip(con, cfg: Config, d: date, where: str = PC_SQL) -> list[list]:
    """The 04:00 -> 04:00 band for the episode view: [start_min, end_min, app_key,
    state] in minutes from the day start, neighbours of the same app and state
    merged. App keys only, never titles. PC devices by default; the phone has its own
    strip (`where=android.PHONE_SQL`)."""
    start, _ = cfg.clock.bounds(d)
    out: list[list] = []
    for s, e, app, state in con.execute(
        "SELECT start_utc, end_utc, app_key, state FROM silver_activity_timeline WHERE story_date = ? "
        f"AND state IN ('active','passive','idle','locked') AND {where} ORDER BY start_utc",
        [d],
    ).fetchall():
        a = round((s - start).total_seconds() / 60, 1)
        b = round((e - start).total_seconds() / 60, 1)
        key = app if state in ("active", "passive", "idle") else None
        if out and out[-1][2] == key and out[-1][3] == state and a - out[-1][1] <= 1:
            out[-1][1] = b
        else:
            out.append([a, b, key, state])
    return out


def story_summary(con, d: date) -> dict:
    beats = con.execute(
        "SELECT beat_id, beat_type, start_local, end_local, duration_sec, strength FROM silver_story_beats WHERE story_date = ? ORDER BY seq", [d]
    ).fetchall()
    cast = con.execute(
        "SELECT cast_id, role FROM silver_cast_appearances WHERE story_date = ? AND role IN ('villain','temptation','sidekick') ORDER BY role", [d]
    ).fetchall()
    return {
        "beats": [{"beat_id": b, "type": t, "start": s, "end": e, "duration_sec": int(du), "strength": int(st)} for b, t, s, e, du, st in beats],
        "cast": {r: c for c, r in cast},
    }


def build_daily_metrics(con, cfg: Config, scrubber: Scrubber, run_id: str, d: date, sources: dict) -> StepResult:
    clock = cfg.clock
    start, end = clock.bounds(d)
    totals = dict(
        con.execute(f"SELECT state, sum(duration_sec) FROM silver_activity_timeline WHERE story_date = ? AND {PC_SQL} GROUP BY state", [d]).fetchall()
    )
    tot = {f"{s}_sec": int(totals.get(s) or 0) for s in ("active", "passive", "idle", "locked", "paused")}
    tot["screen_sec"] = tot["active_sec"] + tot["passive_sec"]
    tot["tracked_sec"] = sum(int(v or 0) for v in totals.values())
    first, last = con.execute(
        f"SELECT min(start_utc), max(end_utc) FROM silver_activity_timeline WHERE story_date = ? AND state IN ('active','passive') AND {PC_SQL}", [d]
    ).fetchone()
    apps = con.execute(
        "SELECT f.app_key, coalesce(a.display_name, f.app_key), sum(f.active_sec), sum(f.passive_sec), sum(f.idle_sec), sum(f.late_night_sec) "
        "FROM fct_app_usage_daily f LEFT JOIN dim_app a ON a.app_key = f.app_key WHERE f.story_date = ? AND f.device_id NOT LIKE 'android-%' "
        "GROUP BY 1,2 ORDER BY sum(f.active_sec) + sum(f.passive_sec) DESC, 1 LIMIT 15",
        [d],
    ).fetchall()
    switches = con.execute(f"SELECT coalesce(sum(switch_count),0) FROM fct_activity_hourly WHERE story_date = ? AND {PC_SQL}", [d]).fetchone()[0]
    late = con.execute(f"SELECT coalesce(sum(late_night_sec),0) FROM fct_app_usage_daily WHERE story_date = ? AND {PC_SQL}", [d]).fetchone()[0]
    arcs = con.execute(
        "SELECT start_utc, end_utc, primary_app, active_sec, switch_count FROM silver_focus_arcs WHERE story_date = ? ORDER BY active_sec DESC, start_utc",
        [d],
    ).fetchall()
    chains = con.execute(
        "SELECT count(*), coalesce(sum(CASE WHEN is_rabbit_hole THEN 1 ELSE 0 END),0) FROM silver_browse_chains WHERE story_date = ?", [d]
    ).fetchone()
    visits, ndoms = con.execute("SELECT count(*), count(DISTINCT domain) FROM bronze_chrome_visits WHERE story_date = ?", [d]).fetchone()
    top_domains = con.execute(
        "SELECT domain, count(*) FROM bronze_chrome_visits WHERE story_date = ? GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 10", [d]
    ).fetchall()
    pct, unlocked, attributed = coverage(con, d)
    dq = con.execute(
        "SELECT check_name, status, value, threshold FROM ops_data_quality WHERE run_id = ? AND story_date = ? ORDER BY check_name", [run_id, d]
    ).fetchall()
    longest = arcs[0] if arcs else None
    metrics = {
        "story_date": d.isoformat(),
        "timezone": clock.tz.label(),
        "day_start": cfg.day_start,
        "window_utc": [start.isoformat() + "Z", end.isoformat() + "Z"],
        "totals": tot,
        "first_activity_local": _local(cfg, first),
        "last_activity_local": _local(cfg, last),
        "app_switches": int(switches),
        "late_night_sec": int(late),
        "top_apps": [
            {"app_key": a, "display_name": n, "active_sec": int(x), "passive_sec": int(p), "idle_sec": int(i), "late_night_sec": int(ln)}
            for a, n, x, p, i, ln in apps
        ],
        "focus": {
            "arc_count": len(arcs),
            "focus_sec": int(sum(a[3] for a in arcs)),
            "longest_arc": (
                {
                    "start_local": _local(cfg, longest[0]),
                    "end_local": _local(cfg, longest[1]),
                    "primary_app": longest[2],
                    "active_sec": int(longest[3]),
                    "switch_count": int(longest[4]),
                }
                if longest
                else None
            ),
        },
        "browsing": {
            "visits": int(visits),
            "distinct_domains": int(ndoms),
            "chains": int(chains[0]),
            "rabbit_holes": int(chains[1]),
            "top_domains": [{"domain": scrubber.scrub_host(dm), "visits": int(n)} for dm, n in top_domains],
        },
        "coverage": {"coverage_pct": pct, "unlocked_sec": unlocked, "attributed_sec": attributed, "target_pct": COVERAGE_TARGET},
        "data_quality": [{"check": c, "status": s, "value": v, "threshold": t} for c, s, v, t in dq],
        "scrubber": {"total": scrubber.total(), "by_rule": scrubber.stats()},
        "sources": sources,
        "story": story_summary(con, d),
        "strip": day_strip(con, cfg, d),
    }
    # Android companion: phone time stays separate from the PC totals (never double-counted)
    late_start = clock.tz.from_local(datetime.combine(d, datetime.min.time()) + timedelta(hours=23))
    phone = android.phone_summary(con, cfg, d, late_start, end)
    if phone:
        metrics["phone"] = phone
        metrics["phone_strip"] = day_strip(con, cfg, d, android.PHONE_SQL)
    from . import music  # noqa: PLC0415

    mu = music.gold(con, cfg, d)  # 0.15: the day's soundtrack
    if mu:
        metrics["music"] = mu
    from . import calendar, health  # noqa: PLC0415

    if hb := health.gold(con, cfg, d):
        metrics["health"] = hb
    if cal := calendar.gold(con, cfg, d):
        metrics["calendar"] = cal
    con.execute("BEGIN")
    con.execute("DELETE FROM gold_daily_metrics WHERE story_date = ?", [d])
    con.execute("INSERT INTO gold_daily_metrics VALUES (?,?,?,?)", [d, json.dumps(metrics), pct, now_utc()])
    con.execute("COMMIT")
    return StepResult(tot["tracked_sec"], 1, f"coverage_pct={pct}")
