"""Data mode: the day as a report. Metrics from gold_daily_metrics compared
with the person's own 7- and 30-day baselines, anomalies by fixed rules, charts
(hourly activity, 30-day trend, top apps; PC and phone) and one line of
commentary in the day's voice (checked by the fact validator, else a template).

Anomaly rules (docs/MODES.md):
  A. >= 5 earlier days with data in the 30-day window, spread > 0:
     |today - avg30| >= 2 x standard deviation and >= the metric's floor  -> high / low
  B. else >= 3 earlier days in the 7-day window, avg7 > 0:
     |today - avg7| >= 50% of avg7 and >= the floor                       -> high / low
  C. today > 0 while every one of >= 3 earlier days was 0                  -> first
Floors: 30 min for durations and clock times, 10 for counts (3 for rabbit holes, notes)."""

from __future__ import annotations

import json
import math
from datetime import date, timedelta

from ..config import Config
from ..story import app_name, fmt_dur
from ..sources.android import PC_SQL, PHONE_SQL
from .common import t, text_errors

# key, kind (dur|count|clock), floor, getter
METRICS = [
    ("screen", "dur", 30),
    ("active", "dur", 30),
    ("focus", "dur", 30),
    ("longest_focus", "dur", 30),
    ("switches", "count", 10),
    ("pages", "count", 10),
    ("sites", "count", 10),
    ("rabbit_holes", "count", 3),
    ("after_23", "dur", 30),
    ("first", "clock", 30),
    ("last", "clock", 30),
    ("phone", "dur", 30),
    ("pickups", "count", 10),
    ("phone_after_23", "dur", 30),
    ("notes", "count", 3),
]
MIN_30, MIN_7 = 5, 3
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["commentary"],
    "properties": {"commentary": {"type": "string", "minLength": 8, "maxLength": 240}},
}


def _clock_min(hm: str | None, day_start_min: int) -> float | None:
    """'08:40' -> minutes since the day start (so 01:30 after midnight is late, not early)."""
    if not hm:
        return None
    h, m = map(int, hm.split(":"))
    return float((h * 60 + m - day_start_min) % 1440)


def _hm(minutes: float, day_start_min: int) -> str:
    v = int(round(minutes + day_start_min)) % 1440
    return f"{v // 60:02d}:{v % 60:02d}"


def values(m: dict, notes: int, day_start_min: int) -> dict:
    """One day's raw metric values (minutes for durations and clock times)."""
    t_ = m.get("totals") or {}
    f = m.get("focus") or {}
    b = m.get("browsing") or {}
    ph = m.get("phone") or {}
    la = f.get("longest_arc") or {}
    return {
        "screen": t_.get("screen_sec", 0) / 60,
        "active": t_.get("active_sec", 0) / 60,
        "focus": f.get("focus_sec", 0) / 60,
        "longest_focus": la.get("active_sec", 0) / 60,
        "switches": m.get("app_switches", 0),
        "pages": b.get("visits", 0),
        "sites": b.get("distinct_domains", 0),
        "rabbit_holes": b.get("rabbit_holes", 0),
        "after_23": m.get("late_night_sec", 0) / 60,
        "first": _clock_min(m.get("first_activity_local"), day_start_min),
        "last": _clock_min(m.get("last_activity_local"), day_start_min),
        "phone": ph.get("phone_sec", 0) / 60,
        "pickups": ph.get("pickups", 0),
        "phone_after_23": ph.get("late_night_sec", 0) / 60,
        "notes": notes,
    }


def _fmt(kind: str, v: float | None, day_start_min: int) -> str | None:
    if v is None:
        return None
    if kind == "dur":
        return fmt_dur(v * 60)
    if kind == "clock":
        return _hm(v, day_start_min)
    return str(int(round(v)))


def _stats(xs: list[float]) -> tuple[float | None, float | None]:
    if not xs:
        return None, None
    mu = sum(xs) / len(xs)
    sd = math.sqrt(sum((x - mu) ** 2 for x in xs) / len(xs)) if len(xs) > 1 else 0.0
    return mu, sd


def anomaly(kind: str, floor: float, today: float | None, prev7: list[float], prev30: list[float]) -> dict | None:
    if today is None:
        return None
    if len(prev30) >= MIN_30:
        mu, sd = _stats(prev30)
        if sd and abs(today - mu) >= 2 * sd and abs(today - mu) >= floor:
            return {"rule": "A", "direction": "high" if today > mu else "low", "vs": "30d"}
    if len(prev7) >= MIN_7:
        mu, _ = _stats(prev7)
        if mu and abs(today - mu) >= 0.5 * mu and abs(today - mu) >= floor:
            return {"rule": "B", "direction": "high" if today > mu else "low", "vs": "7d"}
    hist = prev30 or prev7
    if kind != "clock" and today > 0 and len(hist) >= MIN_7 and all(x == 0 for x in hist):
        return {"rule": "C", "direction": "first", "vs": "30d"}
    return None


def _pct(a: float | None, b: float | None) -> int | None:
    if a is None or not b:
        return None
    return int(round(100 * (a - b) / b))


def history(con, d: date, days: int = 30) -> list[tuple[date, dict, int]]:
    """Earlier days with data in the window, oldest first: (date, metrics, notes)."""
    rows = con.execute(
        "SELECT story_date, metrics_json FROM gold_daily_metrics WHERE story_date >= ? AND story_date < ? ORDER BY story_date",
        [d - timedelta(days=days), d],
    ).fetchall()
    notes = dict(con.execute(
        "SELECT story_date, count(*) FROM silver_voice_insights WHERE story_date >= ? AND story_date < ? GROUP BY 1", [d - timedelta(days=days), d]
    ).fetchall())
    return [(sd, json.loads(mj), int(notes.get(sd, 0))) for sd, mj in rows]


def hourly(con, cfg: Config, d: date) -> list[dict]:
    """24 bars from the day start: PC (active + passive) and phone minutes per local hour."""
    start_h = cfg.clock.day_start.hour if hasattr(cfg.clock.day_start, "hour") else int(str(cfg.day_start)[:2])
    bars = {(start_h + i) % 24: {"hour": (start_h + i) % 24, "pc_min": 0, "phone_min": 0} for i in range(24)}
    for where, key in ((PC_SQL, "pc_min"), (PHONE_SQL, "phone_min")):
        for h, a, p in con.execute(
            f"SELECT local_hour, sum(active_sec), sum(passive_sec) FROM fct_activity_hourly WHERE story_date = ? AND {where} GROUP BY 1", [d]
        ).fetchall():
            if h in bars:
                bars[h][key] = int(round(((a or 0) + (p or 0)) / 60))
    return [bars[(start_h + i) % 24] for i in range(24)]


def build(con, cfg: Config, d: date, notes_today: list[dict], lang: str) -> dict:
    """The deterministic part of the Data page."""
    row = con.execute("SELECT metrics_json FROM gold_daily_metrics WHERE story_date = ?", [d]).fetchone()
    if not row:
        raise ValueError(f"no gold_daily_metrics for {d}")
    m = json.loads(row[0])
    ds = cfg.clock.day_start
    ds_min = ds.hour * 60 + ds.minute if hasattr(ds, "hour") else 240
    today = values(m, len(notes_today), ds_min)
    hist = history(con, d)
    h_vals = [(sd, values(mm, n, ds_min)) for sd, mm, n in hist]
    out = []
    for key, kind, floor in METRICS:
        v = today[key]
        p30 = [x[key] for sd, x in h_vals if x[key] is not None]
        p7 = [x[key] for sd, x in h_vals if x[key] is not None and sd >= d - timedelta(days=7)]
        has_phone = bool(m.get("phone")) or any(x["phone"] for _, x in h_vals)
        if key in ("phone", "pickups", "phone_after_23") and not has_phone:
            continue
        if v is None and not p30:
            continue
        # an average needs MIN_7 earlier days with data: before that there is no baseline to show
        a7, _ = _stats(p7) if len(p7) >= MIN_7 else (None, None)
        a30, _ = _stats(p30) if len(p30) >= MIN_7 else (None, None)
        an = anomaly(kind, floor, v, p7, p30)
        item = {
            "key": key,
            "label": t(f"m.{key}", lang),
            "kind": kind,
            "device": "phone" if key in ("phone", "pickups", "phone_after_23") else "pc",
            "today": _fmt(kind, v, ds_min),
            "today_value": round(v, 1) if v is not None else None,
            "avg_7d": _fmt(kind, a7, ds_min),
            "avg_30d": _fmt(kind, a30, ds_min),
            "days_7d": len(p7),
            "days_30d": len(p30),
            "anomaly": an,
        }
        if kind != "clock":
            item["change_7d_pct"] = _pct(v, a7)
            item["change_30d_pct"] = _pct(v, a30)
        else:
            item["change_7d_min"] = None if a7 is None or v is None else int(round(v - a7))
        out.append(item)
    trend = []
    by_day = {sd: x for sd, x in h_vals} | {d: today}
    for i in range(29, -1, -1):
        dd = d - timedelta(days=i)
        x = by_day.get(dd)
        trend.append({"date": dd.isoformat(), "screen_min": None if x is None else int(round(x["screen"])),
                      "phone_min": None if x is None else int(round(x["phone"]))})
    apps = [{"name": app_name(a["app_key"]), "minutes": int(round((a["active_sec"] + a["passive_sec"]) / 60)), "device": "pc"}
            for a in (m.get("top_apps") or [])[:6] if a["active_sec"] + a["passive_sec"] >= 60]
    phone_apps = [{"name": a["display_name"], "minutes": int(round(a["active_sec"] / 60)), "device": "phone"}
                  for a in ((m.get("phone") or {}).get("top_apps") or [])[:5] if a["active_sec"] >= 60]
    return {
        "metrics": out,
        "anomalies": [x["key"] for x in out if x["anomaly"]],
        "baseline_days": {"7d": max((x["days_7d"] for x in out), default=0), "30d": max((x["days_30d"] for x in out), default=0)},
        "charts": {"hourly": hourly(con, cfg, d), "trend": trend, "apps": apps, "phone_apps": phone_apps},
        "empty": not (today["screen"] or today["phone"] or today["notes"]),
    }


def llm_input(facts: dict, base: dict) -> dict:
    keep = ("key", "label", "today", "avg_7d", "avg_30d", "change_7d_pct", "change_30d_pct", "change_7d_min", "days_7d", "days_30d", "anomaly")

    def one(x):
        m = {k: x[k] for k in keep if x.get(k) is not None}
        for k in ("change_7d_pct", "change_30d_pct"):  # "down 87%" is how people say -87%
            if x.get(k) is not None:
                m[k.replace("_pct", "_abs_pct")] = abs(x[k])
        return m

    return base | {
        "baseline_windows": {"short_days": 7, "long_days": 30, "late_night_from": "23:00"},
        "metrics": [one(x) for x in facts["metrics"]],
        "anomalies": facts["anomalies"],
        "top_apps": [{"name": a["name"], "time": fmt_dur(a["minutes"] * 60)} for a in facts["charts"]["apps"]],
        "phone_top_apps": [{"name": a["name"], "time": fmt_dur(a["minutes"] * 60)} for a in facts["charts"]["phone_apps"]],
    }


def check(words: dict, inp: dict) -> list[str]:
    return text_errors(words, inp)


def template(facts: dict, lang: str) -> dict:
    if facts["empty"]:
        return {"commentary": t("data.empty", lang)}
    by = {x["key"]: x for x in facts["metrics"]}
    order = ["screen", "longest_focus", "after_23", "phone", "switches", "rabbit_holes", "pages", "focus", "first", "last", "pickups", "phone_after_23", "notes", "active", "sites"]
    for k in order:
        x = by.get(k)
        if x and x["anomaly"]:
            a = x["anomaly"]
            if a["direction"] == "first":
                return {"commentary": t("data.first", lang, metric=x["label"], value=x["today"])}
            usual = x["avg_30d"] if a["vs"] == "30d" else x["avg_7d"]
            return {"commentary": t(f"data.{a['direction']}", lang, metric=x["label"], value=x["today"], usual=usual)}
    if facts["baseline_days"]["7d"] < MIN_7 and facts["baseline_days"]["30d"] < MIN_7:
        return {"commentary": t("data.no_history", lang, n=MIN_7)}
    return {"commentary": t("data.typical", lang)}


def fake(inp: dict) -> dict:
    """What the fake test storyteller answers (a valid line built from the input)."""
    x = next((m for m in inp["metrics"] if m.get("anomaly")), None) or (inp["metrics"] or [{}])[0]
    if not x:
        return {"commentary": "A quiet page of numbers (fake storyteller)."}
    return {"commentary": f"{x['label']}: {x.get('today')} (fake storyteller)."}
