"""`pipestory report`: one self-contained HTML file per story day (inline CSS
and SVG, no scripts, fonts or images from anywhere) so the owner can check M1
on their own laptop. Only scrubbed data is shown; scrubber stats are counts."""

from __future__ import annotations

import json
import os
import sys
import webbrowser
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

from . import __version__, db
from .config import Config, Paths

LIGHT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]
DARK = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef"]
SLOTS = len(LIGHT)


def hms(sec) -> str:
    sec = int(sec or 0)
    h, m = divmod(sec // 60, 60)
    if h:
        return f"{h}h {m:02d}m"
    if m:
        return f"{m}m"
    return f"{sec}s"


def e(x) -> str:
    return escape("" if x is None else str(x))


CSS = """
:root{color-scheme:light;--bg:#f7f6f3;--card:#ffffff;--ink:#191919;--ink2:#666666;--line:#e4e2dc;--idle:#cfcdc6;--locked:#5b5f66;--paused:#a9a6a0;--other:#9a9a9a;--good:#0b7a2a;--warn:#a15c00;--bad:#c62828;
""" + "".join(f"--s{i}:{c};" for i, c in enumerate(LIGHT)) + """}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])){color-scheme:dark;--bg:#141414;--card:#1e1e1e;--ink:#efefef;--ink2:#9c9c9c;--line:#333333;--idle:#4a4a4a;--locked:#8a9099;--paused:#6b6b6b;--other:#777777;--good:#4cc36b;--warn:#f0a43a;--bad:#ff6b6b;
""" + "".join(f"--s{i}:{c};" for i, c in enumerate(DARK)) + """}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:980px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:32px 0 10px}
.sub{color:var(--ink2);margin:0 0 20px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.card .k{color:var(--ink2);font-size:12px;text-transform:uppercase;letter-spacing:.04em}
.card .v{font-size:22px;font-weight:600;font-variant-numeric:tabular-nums}
.panel{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;overflow-x:auto}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--ink2);font-weight:500;font-size:13px}
td.n,th.n{text-align:right;white-space:nowrap}
.bar{height:8px;border-radius:0 4px 4px 0;min-width:2px}
.sw{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:-1px}
.legend{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:8px;font-size:13px;color:var(--ink2)}
.chip{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;font-weight:600;border:1px solid currentColor}
.pass,.ok{color:var(--good)}.fail,.failed{color:var(--bad)}.warn,.skip,.skipped{color:var(--warn)}
.hole{color:var(--bad);font-weight:600}
.muted{color:var(--ink2)}
svg text{fill:var(--ink2);font-size:11px}
footer{margin-top:40px;color:var(--ink2);font-size:13px}
code{font-size:13px}
"""


def _color(slot: int | None) -> str:
    return f"var(--s{slot})" if slot is not None else "var(--other)"


def timeline_svg(cfg: Config, d: date, segs, slot_of) -> str:
    start, end = cfg.clock.bounds(d)
    total = (end - start).total_seconds()
    W, H, top = 1000, 64, 8

    def x(t: datetime) -> float:
        return round(max(0.0, min(1.0, (t - start).total_seconds() / total)) * W, 2)

    parts = [
        f'<svg viewBox="0 0 {W} {H + 26}" width="100%" role="img" aria-label="Timeline of the story day from {e(cfg.day_start)} to {e(cfg.day_start)}">',
        '<defs><pattern id="stripe" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        '<rect width="6" height="6" fill="var(--idle)"/><rect width="2" height="6" fill="var(--paused)"/></pattern></defs>',
        f'<rect x="0" y="{top}" width="{W}" height="{H}" rx="4" fill="var(--bg)" stroke="var(--line)"/>',
    ]
    for s, en, app, title, state in segs:
        x0, x1 = x(s), x(en)
        w = max(x1 - x0, 0.6)
        if state in ("active", "passive"):
            fill, y, h = _color(slot_of(app)), top, H
            if state == "passive":
                y, h = top + H * 0.25, H * 0.75
        elif state == "idle":
            fill, y, h = "var(--idle)", top + H * 0.55, H * 0.45
        elif state == "locked":
            fill, y, h = "var(--locked)", top + H * 0.8, H * 0.2
        else:
            fill, y, h = "url(#stripe)", top + H * 0.55, H * 0.45
        lt0 = cfg.clock.tz.to_local(s).strftime("%H:%M:%S")
        lt1 = cfg.clock.tz.to_local(en).strftime("%H:%M:%S")
        tip = f"{lt0}–{lt1} · {state} · {app or '—'} · {title or ''}"
        parts.append(f'<rect x="{x0}" y="{round(y, 2)}" width="{round(w, 2)}" height="{round(h, 2)}" fill="{fill}"><title>{e(tip)}</title></rect>')
    ds = datetime.combine(d, cfg.clock.day_start)
    for hh in range(0, 25, 2):
        lt = ds + timedelta(hours=hh)
        xx = x(cfg.clock.tz.from_local(lt)) if hh < 24 else W
        parts.append(f'<line x1="{xx}" x2="{xx}" y1="{top + H}" y2="{top + H + 5}" stroke="var(--line)"/>')
        anchor = "start" if hh == 0 else "end" if hh == 24 else "middle"
        parts.append(f'<text x="{xx}" y="{top + H + 18}" text-anchor="{anchor}">{lt.strftime("%H:%M")}</text>')
    parts.append("</svg>")
    return "".join(parts)


def hourly_svg(hours: dict[int, tuple[int, int]], order: list[int]) -> str:
    W, H = 1000, 120
    bw = W / 24
    mx = max([a + p for a, p in hours.values()] + [1])
    out = [f'<svg viewBox="0 0 {W} {H + 22}" width="100%" role="img" aria-label="Active and passive minutes per local hour">']
    for i, hr in enumerate(order):
        a, p = hours.get(hr, (0, 0))
        ha, hp = H * a / mx, H * p / mx
        x0 = round(i * bw + 3, 2)
        w = round(bw - 6, 2)
        if a:
            out.append(f'<rect x="{x0}" y="{round(H - ha, 2)}" width="{w}" height="{round(ha, 2)}" rx="2" fill="var(--s0)"><title>{hr:02d}:00 active {hms(a)}</title></rect>')
        if p:
            out.append(
                f'<rect x="{x0}" y="{round(H - ha - hp - (2 if a else 0), 2)}" width="{w}" height="{round(hp, 2)}" rx="2" fill="var(--s1)"><title>{hr:02d}:00 passive {hms(p)}</title></rect>'
            )
        if i % 2 == 0:
            out.append(f'<text x="{round(i * bw + bw / 2, 2)}" y="{H + 16}" text-anchor="middle">{hr:02d}</text>')
    out.append(f'<line x1="0" x2="{W}" y1="{H}" y2="{H}" stroke="var(--line)"/></svg>')
    return "".join(out)


def build_html(home: Path, d: date) -> str:
    cfg = Config.load(home)
    paths = Paths(home)
    con = db.connect(paths.db)
    try:
        row = con.execute("SELECT metrics_json, coverage_pct, built_at FROM gold_daily_metrics WHERE story_date = ?", [d]).fetchone()
        if not row:
            raise SystemExit(f"{d} has not been built yet: run `pipestory run --date {d}` first")
        m = json.loads(row[0])
        segs = con.execute(
            "SELECT start_utc, end_utc, app_key, title_scrubbed, state FROM silver_activity_timeline WHERE story_date = ? ORDER BY start_utc", [d]
        ).fetchall()
        arcs = con.execute(
            "SELECT start_utc, end_utc, primary_app, active_sec, switch_count, segment_count FROM silver_focus_arcs WHERE story_date = ? ORDER BY start_utc",
            [d],
        ).fetchall()
        chains = con.execute(
            "SELECT start_utc, end_utc, page_count, distinct_domains, work_pct, is_rabbit_hole, rabbit_hole_start_utc, top_domains "
            "FROM silver_browse_chains WHERE story_date = ? ORDER BY start_utc",
            [d],
        ).fetchall()
        hourly_rows = con.execute(
            "SELECT local_hour, sum(active_sec), sum(passive_sec) FROM fct_activity_hourly WHERE story_date = ? GROUP BY 1", [d]
        ).fetchall()
        dq = con.execute(
            "SELECT check_name, status, value, threshold, detail FROM ops_data_quality WHERE story_date = ? AND run_id = "
            "(SELECT run_id FROM ops_data_quality WHERE story_date = ? ORDER BY checked_at DESC LIMIT 1) ORDER BY check_name",
            [d, d],
        ).fetchall()
        ops = con.execute(
            "SELECT step, status, rows_in, rows_out, message, run_id FROM ops_pipeline_runs WHERE story_date = ? AND run_id = "
            "(SELECT run_id FROM ops_pipeline_runs WHERE story_date = ? AND step = 'gold_daily_metrics' ORDER BY started_at DESC LIMIT 1) "
            "ORDER BY started_at",
            [d, d],
        ).fetchall()
        attrib = dict(con.execute("SELECT match_type, count(*) FROM silver_tab_attribution WHERE story_date = ? GROUP BY 1", [d]).fetchall())
    finally:
        con.close()

    tz = cfg.clock.tz
    loc = lambda t: tz.to_local(t).strftime("%H:%M") if t else "—"  # noqa: E731
    top = m["top_apps"]
    slot_map = {a["app_key"].lower(): i for i, a in enumerate(top[:SLOTS])}
    slot_of = lambda app: slot_map.get((app or "").lower())  # noqa: E731
    t = m["totals"]
    cov = m["coverage"]["coverage_pct"]
    holes = m["browsing"]["rabbit_holes"]
    longest = m["focus"]["longest_arc"]
    pretty_day = datetime.combine(d, datetime.min.time()).strftime("%A, %d %B %Y")

    cards = [
        ("Screen time", hms(t["screen_sec"])),
        ("Active", hms(t["active_sec"])),
        ("Passive", hms(t["passive_sec"])),
        ("Idle", hms(t["idle_sec"])),
        ("Locked", hms(t["locked_sec"])),
        ("First → last", f'{m["first_activity_local"] or "—"} → {m["last_activity_local"] or "—"}'),
        ("App switches", m["app_switches"]),
        ("Focus arcs", m["focus"]["arc_count"]),
        ("Longest focus", hms(longest["active_sec"]) if longest else "—"),
        ("Chrome pages", m["browsing"]["visits"]),
        ("Rabbit holes", holes),
        ("Coverage", f"{cov:.1f}%" if cov is not None else "n/a"),
    ]
    h = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>PipeStory {d.isoformat()}</title><style>{CSS}</style></head><body><main>",
        f"<h1>PipeStory · {e(pretty_day)}</h1>",
        f"<p class='sub'>Story day {e(m['day_start'])} → {e(m['day_start'])} (timezone {e(m['timezone'])}). M1 check report: the raw material a future episode is built from.</p>",
        "<div class='cards'>" + "".join(f"<div class='card'><div class='k'>{e(k)}</div><div class='v'>{e(v)}</div></div>" for k, v in cards) + "</div>",
        "<h2>Day strip</h2><div class='panel'>",
        timeline_svg(cfg, d, segs, slot_of),
        "<div class='legend'>"
        + "".join(f"<span><span class='sw' style='background:{_color(i)}'></span>{e(a['display_name'])}</span>" for i, a in enumerate(top[:SLOTS]))
        + ("<span><span class='sw' style='background:var(--other)'></span>Other apps</span>" if len(top) > SLOTS else "")
        + "<span><span class='sw' style='background:var(--idle)'></span>Idle (lower band)</span>"
        + "<span><span class='sw' style='background:var(--locked)'></span>Locked (thin band)</span>"
        + "<span><span class='sw' style='background:url(#stripe);background:repeating-linear-gradient(45deg,var(--idle) 0 4px,var(--paused) 4px 6px)'></span>Paused</span>"
        + "<span class='muted'>Passive = shorter bar. Hover a block for time, app and scrubbed title.</span></div></div>",
        "<h2>Activity by hour</h2><div class='panel'>",
        hourly_svg({hr: (int(a or 0), int(p or 0)) for hr, a, p in hourly_rows}, [(cfg.clock.day_start.hour + i) % 24 for i in range(24)]),
        "<div class='legend'><span><span class='sw' style='background:var(--s0)'></span>Active</span><span><span class='sw' style='background:var(--s1)'></span>Passive</span></div></div>",
    ]
    # leaderboard
    mx = max([a["active_sec"] + a["passive_sec"] for a in top] + [1])
    h.append("<h2>App leaderboard</h2><div class='panel'><table><tr><th>App</th><th class='n'>Active</th><th class='n'>Passive</th><th class='n'>Idle</th><th class='n'>After 23:00</th><th style='width:35%'></th></tr>")
    for a in top:
        tot = a["active_sec"] + a["passive_sec"]
        h.append(
            f"<tr><td><span class='sw' style='background:{_color(slot_of(a['app_key']))}'></span>{e(a['display_name'])} <span class='muted'>{e(a['app_key'])}</span></td>"
            f"<td class='n'>{hms(a['active_sec'])}</td><td class='n'>{hms(a['passive_sec'])}</td><td class='n'>{hms(a['idle_sec'])}</td><td class='n'>{hms(a['late_night_sec'])}</td>"
            f"<td><div class='bar' style='width:{100 * tot / mx:.1f}%;background:{_color(slot_of(a['app_key']))}'></div></td></tr>"
        )
    if not top:
        h.append("<tr><td colspan='6' class='muted'>No app activity recorded for this day.</td></tr>")
    h.append("</table></div>")
    # focus arcs
    h.append("<h2>Focus arcs</h2><p class='muted'>Runs of active work where breaks stay under 10 minutes.</p><div class='panel'><table>")
    h.append("<tr><th>Start</th><th>End</th><th class='n'>Active</th><th>Main app</th><th class='n'>Switches</th><th class='n'>Segments</th></tr>")
    for s, en, app, act, sw, n in arcs:
        star = " ★ longest" if longest and act == longest["active_sec"] and loc(s) == longest["start_local"] else ""
        h.append(f"<tr><td>{loc(s)}</td><td>{loc(en)}</td><td class='n'>{hms(act)}</td><td>{e(app)}<span class='muted'>{star}</span></td><td class='n'>{sw}</td><td class='n'>{n}</td></tr>")
    if not arcs:
        h.append("<tr><td colspan='6' class='muted'>No focus arcs.</td></tr>")
    h.append("</table></div>")
    # browse chains
    h.append(
        "<h2>Browse chains</h2><p class='muted'>Chrome visits with no gap over 15 minutes. Rabbit hole = at least 5 pages and 3 domains within 15 minutes, at most half on work domains.</p><div class='panel'><table>"
    )
    h.append("<tr><th>Start</th><th>End</th><th class='n'>Pages</th><th class='n'>Domains</th><th class='n'>Work %</th><th>Rabbit hole</th><th>Top domains</th></tr>")
    for s, en, pages, doms, work, hole, hstart, topd in chains:
        flag = f"<span class='hole'>⚑ yes, from {loc(hstart)}</span>" if hole else "<span class='muted'>no</span>"
        h.append(
            f"<tr><td>{loc(s)}</td><td>{loc(en)}</td><td class='n'>{pages}</td><td class='n'>{doms}</td><td class='n'>{work:.0f}%</td><td>{flag}</td><td>{e(', '.join(json.loads(topd or '[]')))}</td></tr>"
        )
    if not chains:
        h.append("<tr><td colspan='7' class='muted'>No Chrome history for this day (or Chrome not found).</td></tr>")
    h.append("</table>")
    if attrib:
        h.append("<p class='muted'>Chrome time matched to a tab: " + ", ".join(f"{e(k)} {v}" for k, v in sorted(attrib.items())) + " segment(s).</p>")
    h.append("</div>")
    # coverage + dq
    h.append(
        f"<h2>Coverage and data quality</h2><div class='panel'><p>Coverage: <b>{f'{cov:.1f}%' if cov is not None else 'n/a'}</b> of unlocked screen time "
        f"({hms(m['coverage']['attributed_sec'])} of {hms(m['coverage']['unlocked_sec'])}) is attributed to a named app. Target ≥ {m['coverage']['target_pct']:.0f}%.</p>"
    )
    h.append("<table><tr><th>Check</th><th>Status</th><th class='n'>Value</th><th class='n'>Threshold</th><th>Detail</th></tr>")
    for c, st, v, th, det in dq:
        h.append(
            f"<tr><td>{e(c)}</td><td><span class='chip {e(st)}'>{'✓' if st == 'pass' else '✗' if st == 'fail' else '!'} {e(st)}</span></td>"
            f"<td class='n'>{'' if v is None else f'{v:g}'}</td><td class='n'>{'' if th is None else f'{th:g}'}</td><td>{e(det)}</td></tr>"
        )
    h.append("</table></div>")
    # scrubber
    sc = m["scrubber"]
    h.append(
        f"<h2>Privacy scrubber</h2><div class='panel'><p>{sc['total']} item(s) redacted or masked while building this day. "
        "Only counts are shown here; the redacted values are never stored in silver or gold.</p><table><tr><th>Rule</th><th class='n'>Count</th></tr>"
    )
    for k, v in sc["by_rule"].items():
        h.append(f"<tr><td>{e(k)}</td><td class='n'>{v}</td></tr>")
    if not sc["by_rule"]:
        h.append("<tr><td colspan='2' class='muted'>Nothing needed redacting.</td></tr>")
    h.append("</table></div>")
    # ops
    h.append("<h2>Pipeline steps</h2><div class='panel'><table><tr><th>Step</th><th>Status</th><th class='n'>Rows in</th><th class='n'>Rows out</th><th>Message</th></tr>")
    for step, st, ri, ro, msg, _ in ops:
        h.append(f"<tr><td>{e(step)}</td><td><span class='chip {e(st)}'>{e(st)}</span></td><td class='n'>{ri}</td><td class='n'>{ro}</td><td>{e(msg)}</td></tr>")
    h.append("</table>")
    if ops:
        h.append(f"<p class='muted'>Run <code>{e(ops[0][5])}</code>, built {e(row[2].strftime('%Y-%m-%d %H:%M:%S'))} UTC.</p>")
    h.append("</div>")
    h.append(
        f"<footer>PipeStory pipeline {e(__version__)} · data folder <code>{e(home)}</code> · "
        f"report <code>{e(paths.reports / (d.isoformat() + '.html'))}</code> · everything stays on this computer.</footer></main></body></html>"
    )
    return "".join(h)


def write_report(home: Path, d: date, open_it: bool = True) -> Path:
    html = build_html(home, d)
    out = Paths(home).reports / f"{d.isoformat()}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    if open_it:
        if sys.platform == "win32":
            os.startfile(str(out))  # type: ignore[attr-defined]
        else:
            webbrowser.open(out.as_uri())
    return out
