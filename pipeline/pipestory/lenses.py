"""Lenses: new perspectives on the day, after the main story (0.17).

Every lens is a small bundle of facts computed here, in Python, from the day's
silver/gold data and the last days' gold metrics. The narrator only writes the
words around them (and marks any guess as a guess); the fact validator checks
every number against these bundles like everything else in INPUT.

    energy      sharp vs fading by time of day
    avoidance   what was put off or switched away from
    patterns    today against the usual week
    small_wins  the small things that went right
    influences  apps, sites, music (and notes) that shaped the day
    zoom_out    today against the week and the weekly goal

`compute()` returns the lenses the data supports (a lens with too little to say
is simply absent); `select()` picks which of them tell today's story, rotating so
the same lens does not open every episode. Quiet days get none: they stay short.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date, datetime, timedelta

from .config import Config
from .story import _timeline, app_name, fmt_dur, minutes

LENS_IDS = ("energy", "avoidance", "patterns", "small_wins", "influences", "zoom_out")
# lenses told per episode: standard ~6 min read, deep ~10 min
COUNT = {"standard": 3, "deep": 5}
# how many earlier episodes count against a lens, and how much (a lens used last time is
# almost never used again; two episodes ago, still unlikely)
RECENT_PENALTY = (70, 40, 20, 8)
HISTORY_DAYS = 7
MIN_HISTORY_DAYS = 3
PARTS = (("morning", 0, 12), ("afternoon", 12, 17), ("evening", 17, 23), ("late_night", 23, 24))
SAME_BAND = 0.15  # within 15% of the usual = "about the same"


# ------------------------------------------------------------------ helpers --


def _part(hour: int, day_start_h: int) -> str:
    """Block of the day for a local hour; the small hours after midnight belong to the
    late night, the hours between the day start and 06:00 to the morning."""
    if hour < day_start_h:
        return "late_night"
    for name, lo, hi in PARTS:
        if lo <= hour < hi:
            return name
    return "late_night"


def _vs(today: float, usual: float) -> str:
    if usual <= 0:
        return "more" if today > 0 else "same"
    r = (today - usual) / usual
    return "same" if abs(r) <= SAME_BAND else ("more" if r > 0 else "less")


def _clock_mean(values: list[str], day_start_h: int) -> str | None:
    """Mean of clock times (HH:MM) across days, the small hours counted after midnight."""
    mins = []
    for v in values:
        try:
            h, m = map(int, v.split(":"))
        except (ValueError, AttributeError):
            continue
        mins.append((h + 24 if h < day_start_h else h) * 60 + m)
    if not mins:
        return None
    mean = round(sum(mins) / len(mins)) % (24 * 60)
    return f"{mean // 60:02d}:{mean % 60:02d}"


def _to_min(hm: str | None, day_start_h: int) -> int | None:
    try:
        h, m = map(int, (hm or "").split(":"))
    except ValueError:
        return None
    return (h + 24 if h < day_start_h else h) * 60 + m


def history(con, d: date, n: int = HISTORY_DAYS) -> list[dict]:
    """Gold metrics of the last `n` days before `d` that have screen time, newest first."""
    out = []
    for sd, mj in con.execute(
        "SELECT story_date, metrics_json FROM gold_daily_metrics WHERE story_date < ? ORDER BY story_date DESC LIMIT ?", [d, n * 2]
    ).fetchall():
        try:
            m = json.loads(mj)
        except ValueError:
            continue
        if (m.get("totals") or {}).get("screen_sec", 0) >= 600:
            out.append(m | {"_date": sd})
        if len(out) >= n:
            break
    return out


# ------------------------------------------------------------------- lenses --


def _energy(con, cfg: Config, d: date, arcs: list) -> dict | None:
    tz = cfg.clock.tz
    ds_h = cfg.clock.day_start.hour
    blocks: dict[str, dict] = {}
    prev_app = None
    for _sid, s, e, app, _title, state, _dur in _timeline(con, d):
        if state != "active":
            continue
        name = _part(tz.to_local(s).hour, ds_h)
        b = blocks.setdefault(name, {"active": 0, "switches": 0, "first": tz.to_local(s).strftime("%H:%M"), "last": ""})
        b["active"] += int((e - s).total_seconds())
        b["last"] = tz.to_local(e).strftime("%H:%M")
        if prev_app is not None and app != prev_app:
            b["switches"] += 1
        prev_app = app
    for a in arcs:  # (arc_id, start_utc, end_utc, primary_app, switch_count, active_sec, segment_count)
        name = _part(tz.to_local(a[1]).hour, ds_h)
        if name in blocks and a[5] > blocks[name].get("focus_sec", 0):
            blocks[name]["focus_sec"] = int(a[5])
            blocks[name]["focus_app"] = app_name(a[3])
    rows = []
    for name, *_ in PARTS:
        b = blocks.get(name)
        if not b or b["active"] < 600:
            continue
        hours = max(b["active"] / 3600, 0.25)
        rows.append(
            {
                "part": name,
                "from": b["first"],
                "to": b["last"],
                "active": fmt_dur(b["active"]),
                "active_min": minutes(b["active"]),
                "longest_focus": fmt_dur(b.get("focus_sec", 0)),
                "longest_focus_min": minutes(b.get("focus_sec", 0)),
                "focus_app": b.get("focus_app"),
                "app_switches": b["switches"],
                "_per_hour": b["switches"] / hours,
                "_focus": b.get("focus_sec", 0),
            }
        )
    if len(rows) < 2:
        return None
    # sharpest = the longest unbroken focus (ties: fewest switches per active hour)
    sharp = max(rows, key=lambda r: (r["_focus"], -r["_per_hour"]))
    later = [r for r in rows if rows.index(r) > rows.index(sharp)]
    fading = next((r for r in later if r["active_min"] >= 30 and (r["_focus"] < sharp["_focus"] * 0.5 or r["_per_hour"] > sharp["_per_hour"] * 2 + 3)), None)
    facts = {
        "parts": [{k: v for k, v in r.items() if not k.startswith("_") and v not in (None, "")} for r in rows],
        "sharpest_part": sharp["part"],
    }
    if fading:
        facts["fading_part"] = fading["part"]
    spread = (sharp["_focus"] - min(r["_focus"] for r in rows)) / 60
    return {"facts": facts, "score": 45 + min(25, int(spread / 6)) + (8 if fading else 0)}


def _avoidance(con, d: date, cast: list[dict], beats: list[dict]) -> dict | None:
    facts: dict = {}
    score = 30
    tempt = next((c for c in cast if c["role"] == "temptation"), None)
    if tempt:
        t = {"name": tempt["name"], **{k: v for k, v in (tempt.get("today") or {}).items() if k in ("time", "visits")}}
        facts["temptation"] = t
        score += 18
    vill = next((c for c in cast if c["role"] == "villain"), None)
    if vill and (vill.get("today") or {}).get("returns", 0) >= 2:
        facts["came_back_to"] = {"name": vill["name"], "returns": vill["today"]["returns"], "kind": vill["kind"]}
        score += 14 + min(10, 2 * vill["today"]["returns"])
    hops: Counter = Counter()
    prev = None
    quick = 0
    for _sid, s, e, app, _title, state, _dur in _timeline(con, d):
        if state != "active":
            continue
        if (e - s).total_seconds() < 120:
            quick += 1
        if prev is not None and app != prev:
            hops[(prev, app)] += 1
        prev = app
    top = [(k, n) for k, n in hops.most_common(2) if n >= 3]
    if top:
        facts["most_repeated_switches"] = [{"from": app_name(a), "to": app_name(b), "times": n} for (a, b), n in top]
        score += 8 + min(12, top[0][1])
    aways = sorted((b for b in beats if b["type"] == "interlude"), key=lambda b: -b["duration_sec"])[:2]
    if aways:
        facts["away_stretches"] = [{"from": b["start"], "to": b["end"], "length": b["receipts"].get("duration")} for b in aways]
        score += 6
    if quick >= 6:
        facts["quick_peeks"] = quick  # active stretches under two minutes
    if not (tempt or "came_back_to" in facts or top):
        return None
    return {"facts": facts, "score": score}


def _patterns(m: dict, hist: list[dict], cfg: Config) -> dict | None:
    if len(hist) < MIN_HISTORY_DAYS:
        return None
    ds_h = cfg.clock.day_start.hour
    n = len(hist)
    avg = lambda vals: sum(vals) / len(vals)  # noqa: E731
    rows = []

    def add(what: str, today_sec: float, vals: list[float], dur: bool = True):
        usual = avg(vals)
        v = _vs(today_sec, usual)
        rows.append(
            {
                "what": what,
                "today": fmt_dur(today_sec) if dur else int(round(today_sec)),
                "usual": fmt_dur(usual) if dur else int(round(usual)),
                "vs_usual": v,
            }
        )

    add("screen_time", m["totals"]["screen_sec"], [h["totals"]["screen_sec"] for h in hist])
    foc = lambda x: ((x.get("focus") or {}).get("longest_arc") or {}).get("active_sec", 0)  # noqa: E731
    if foc(m) or any(foc(h) for h in hist):
        add("longest_focus", foc(m), [foc(h) for h in hist])
    add("app_switches", m.get("app_switches", 0), [h.get("app_switches", 0) for h in hist], dur=False)
    late = lambda x: x.get("late_night_sec", 0)  # noqa: E731
    if late(m) or any(late(h) for h in hist):
        add("after_23_time", late(m), [late(h) for h in hist])
    out: dict = {"days_compared": n, "compared": rows}
    fa = _clock_mean([h.get("first_activity_local") for h in hist], ds_h)
    la = _clock_mean([h.get("last_activity_local") for h in hist], ds_h)
    if fa and m.get("first_activity_local"):
        out["first_activity"] = {"today": m["first_activity_local"], "usual": fa}
    if la and m.get("last_activity_local"):
        out["last_activity"] = {"today": m["last_activity_local"], "usual": la}
    differs = sum(1 for r in rows if r["vs_usual"] != "same")
    return {"facts": out, "score": 32 + 9 * differs}


def _small_wins(m: dict, hist: list[dict], beats: list[dict], arcs: list, cfg: Config, notes: list[dict]) -> dict | None:
    wins: list[dict] = []
    ds_h = cfg.clock.day_start.hour
    foc = lambda x: ((x.get("focus") or {}).get("longest_arc") or {}).get("active_sec", 0)  # noqa: E731
    today_foc = foc(m)
    if hist and today_foc >= 1800 and today_foc >= max(foc(h) for h in hist):
        wins.append({"kind": "best_focus_in_days", "focus": fmt_dur(today_foc), "days_compared": len(hist)})
    elif today_foc >= 2700:
        wins.append({"kind": "long_focus", "focus": fmt_dur(today_foc), "app": app_name(m["focus"]["longest_arc"]["primary_app"])})
    nf = next((b for b in beats if b["type"] == "breakthrough" and "new_file" in b["receipts"]), None)
    if nf:
        wins.append({"kind": "new_file", "file": nf["receipts"]["new_file"], "time_on_file": nf["receipts"].get("time_on_file")})
    if len(hist) >= MIN_HISTORY_DAYS:
        avg_sw = sum(h.get("app_switches", 0) for h in hist) / len(hist)
        if avg_sw >= 10 and m.get("app_switches", 0) <= avg_sw * 0.75:
            wins.append({"kind": "calmer_switching", "app_switches": m.get("app_switches", 0), "usual": int(round(avg_sw))})
        fa_t, fa_u = _to_min(m.get("first_activity_local"), ds_h), _to_min(_clock_mean([h.get("first_activity_local") for h in hist], ds_h), ds_h)
        if fa_t is not None and fa_u is not None and fa_u - fa_t >= 25:
            wins.append({"kind": "earlier_start", "first_activity": m["first_activity_local"], "usual": _clock_mean([h.get("first_activity_local") for h in hist], ds_h)})
        late_h = [h.get("late_night_sec", 0) for h in hist]
        if sum(late_h) / len(late_h) >= 1800 and m.get("late_night_sec", 0) < 600:
            wins.append({"kind": "lighter_late_night", "after_23_time": fmt_dur(m.get("late_night_sec", 0)), "usual": fmt_dur(sum(late_h) / len(late_h))})
    arcs_long = [a for a in arcs if a[5] >= 2400]
    if len(arcs_long) >= 2:
        wins.append({"kind": "several_long_arcs", "arcs": len(arcs_long), "minimum": "40 min"})
    pr = [p for n in notes for p in (n.get("promises") or [])]
    if pr:
        wins.append({"kind": "said_it_out_loud", "promises": len(pr)})
    if not wins:
        return None
    return {"facts": {"wins": wins[:5]}, "score": 36 + 8 * min(len(wins), 4)}


def _influences(m: dict, cast: list[dict], soundtrack: dict | None, notes: list[dict]) -> dict | None:
    groups = 0
    facts: dict = {}
    apps = [a for a in (m.get("top_apps") or []) if a["active_sec"] + a["passive_sec"] >= 600][:3]
    if apps:
        facts["apps"] = [{"name": app_name(a["app_key"]), "time": fmt_dur(a["active_sec"] + a["passive_sec"])} for a in apps]
        groups += 1
    sites = [x["domain"] for x in (m.get("browsing") or {}).get("top_domains", [])[:3] if x.get("domain") and not x["domain"].startswith("[")]
    if sites:
        facts["sites"] = sites
        groups += 1
    ph = (m.get("phone") or {}).get("top_apps") or []
    ph = [a for a in ph if a["active_sec"] >= 600][:2]
    if ph:
        facts["phone_apps"] = [{"name": a["display_name"], "time": fmt_dur(a["active_sec"])} for a in ph]
        groups += 1
    if soundtrack and soundtrack.get("tracks"):
        facts["music"] = {"listened": soundtrack.get("listened"), "top_artist": soundtrack.get("top_artist"), "songs": len(soundtrack["tracks"])}
        facts["music"] = {k: v for k, v in facts["music"].items() if v}
        groups += 2  # a soundtrack is the most personal influence
    if notes:
        facts["voice_notes_at"] = [n["time"] for n in notes if n.get("time")][:3]  # what they said is in notes_today
        groups += 1
    if groups < 2:
        return None
    return {"facts": facts, "score": 28 + 7 * groups}


def _zoom_out(m: dict, d: date, hist_all: list[dict], profile: dict) -> dict | None:
    goal = (profile or {}).get("weekly_goal")
    monday = d - timedelta(days=d.weekday())
    week = [h for h in hist_all if h["_date"] >= monday]
    if not goal and not week:
        return None
    foc = lambda x: ((x.get("focus") or {}).get("longest_arc") or {}).get("active_sec", 0)  # noqa: E731
    screen = m["totals"]["screen_sec"] + sum(h["totals"]["screen_sec"] for h in week)
    best = max([foc(m)] + [foc(h) for h in week])
    facts = {
        "weekday_no": d.weekday() + 1,  # Monday = 1
        "days_with_data_this_week": 1 + len(week),
        "week_screen_time": fmt_dur(screen),
        "week_screen_min": minutes(screen),
        "today_longest_focus": fmt_dur(foc(m)),
        "today_was_best_focus_of_week": bool(week) and foc(m) >= best > 0,
    }
    if week:
        facts["best_other_focus_this_week"] = fmt_dur(max(foc(h) for h in week))
    if goal:
        facts["weekly_goal"] = goal
    return {"facts": facts, "score": 36 + (22 if goal else 0) + (6 if len(week) >= 2 else 0)}


# -------------------------------------------------------------- orchestrate --


def compute(con, cfg: Config, d: date, m: dict, beats: list[dict], cast: list[dict], profile: dict, soundtrack: dict | None, notes: list[dict]) -> dict[str, dict]:
    """Every lens the day's data supports: {lens_id: {"facts": {...}, "score": n}}."""
    arcs = con.execute(
        "SELECT arc_id, start_utc, end_utc, primary_app, switch_count, active_sec, segment_count FROM silver_focus_arcs WHERE story_date = ? ORDER BY start_utc", [d]
    ).fetchall()
    hist_all = history(con, d)
    hist = hist_all  # the usual week: the last days that had screen time
    found = {
        "energy": _energy(con, cfg, d, arcs),
        "avoidance": _avoidance(con, d, cast, beats),
        "patterns": _patterns(m, hist, cfg),
        "small_wins": _small_wins(m, hist, beats, arcs, cfg, notes),
        "influences": _influences(m, cast, soundtrack, notes),
        "zoom_out": _zoom_out(m, d, hist_all, profile),
    }
    return {k: v for k, v in found.items() if v}


def recent_lens_ids(con, d: date, n: int = len(RECENT_PENALTY)) -> list[list[str]]:
    """Lens ids of the last `n` episodes before `d`, newest first."""
    out = []
    for (ej,) in con.execute(
        "SELECT episode_json FROM gold_episodes WHERE story_date < ? AND mode = 'story' ORDER BY story_date DESC LIMIT ?", [d, n]
    ).fetchall():
        try:
            out.append([x.get("lens_id") for x in (json.loads(ej).get("lenses") or []) if isinstance(x, dict)])
        except ValueError:
            out.append([])
    return out


def select(candidates: dict[str, dict], recent: list[list[str]], depth: str, d: date, quiet: bool = False) -> list[str]:
    """Which lenses tell today: the most notable, minus the ones used in the last
    episodes (a rotation, not a ranking), with a date-seeded tie-break so two equal lenses
    take turns. Quiet days get none; a standard episode tells 3, a deeper one 5."""
    if quiet or not candidates:
        return []
    want = COUNT.get(depth, COUNT["standard"])

    def rank(lid: str) -> tuple:
        pen = sum(p for i, p in enumerate(RECENT_PENALTY) if i < len(recent) and lid in (recent[i] or []))
        tie = int(hashlib.sha256(f"{d.isoformat()}|{lid}".encode()).hexdigest()[:6], 16)
        return (-(candidates[lid]["score"] - pen), tie)

    return sorted(sorted(candidates, key=rank)[:want], key=LENS_IDS.index)


def for_input(candidates: dict[str, dict], chosen: list[str]) -> list[dict]:
    return [{"lens_id": lid, "facts": candidates[lid]["facts"]} for lid in chosen]
