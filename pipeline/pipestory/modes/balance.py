"""Balance mode (optional; can be hidden in Settings): breaks, late nights,
focus vs fragmentation, phone time and gentle suggestions.

Facts from the scrubbed PC timeline, the phone and gold metrics. A break is a
gap of >= 5 min between two moments on screen (idle, locked or no data). A
stretch is on-screen time without such a gap. Suggestions are picked by fixed
rules (at most 3, in this order):
  long_stretch  longest stretch >= 2 h
  late_night    PC after 23:00 >= 30 min
  phone_late    phone after 23:00 >= 30 min
  few_breaks    >= 4 h on screen and at most 1 break
  fragmented    >= 2 hours with >= 15 app switches
  good          none of the above and >= 1 h on screen
The storyteller words a reflection and the suggestions (offer, never order:
"you should/must/need to" is rejected); Roast is softened after a low note."""

from __future__ import annotations

import json
from datetime import date, timedelta

from ..config import Config
from ..sources.android import PC_SQL
from ..story import fmt_dur
from .common import PREACHY, id_errors, t, text_errors

BREAK_SEC = 5 * 60
LONG_STRETCH_SEC = 2 * 3600
LATE_SEC = 30 * 60
FEW_BREAKS_SCREEN_SEC = 4 * 3600
FRAGMENTED_SWITCHES = 15
RULES = ["long_stretch", "late_night", "phone_late", "few_breaks", "fragmented"]
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["reflection", "suggestions"],
    "properties": {
        "reflection": {"type": "string", "minLength": 8, "maxLength": 320},
        "suggestions": {"type": "array", "maxItems": 3, "items": {
            "type": "object", "additionalProperties": False, "required": ["rule_id", "text"],
            "properties": {"rule_id": {"type": "string"}, "text": {"type": "string", "minLength": 8, "maxLength": 240}}}},
    },
}


def build(con, cfg: Config, d: date) -> dict:
    m = json.loads(con.execute("SELECT metrics_json FROM gold_daily_metrics WHERE story_date = ?", [d]).fetchone()[0])
    tz = cfg.clock.tz
    rows = con.execute(
        f"SELECT start_utc, end_utc FROM silver_activity_timeline WHERE story_date = ? AND {PC_SQL} AND state IN ('active', 'passive') ORDER BY start_utc", [d]
    ).fetchall()
    stretches: list[list] = []
    breaks: list[dict] = []
    for s, e in rows:
        if stretches and (s - stretches[-1][1]).total_seconds() < BREAK_SEC:
            stretches[-1][1] = max(stretches[-1][1], e)
        else:
            if stretches:
                gap = int((s - stretches[-1][1]).total_seconds())
                breaks.append({"start": tz.to_local(stretches[-1][1]).strftime("%H:%M"), "end": tz.to_local(s).strftime("%H:%M"), "duration": fmt_dur(gap), "sec": gap})
            stretches.append([s, e])
    longest = max(stretches, key=lambda x: (x[1] - x[0]).total_seconds(), default=None)
    t_ = m.get("totals") or {}
    focus = (m.get("focus") or {}).get("focus_sec", 0)
    active = t_.get("active_sec", 0)
    hours = con.execute(f"SELECT local_hour, sum(switch_count) FROM fct_activity_hourly WHERE story_date = ? AND {PC_SQL} GROUP BY 1 ORDER BY 1", [d]).fetchall()
    frag = [h for h, n in hours if (n or 0) >= FRAGMENTED_SWITCHES]
    ph = m.get("phone") or {}
    late7 = 0
    for sd, mj in con.execute("SELECT story_date, metrics_json FROM gold_daily_metrics WHERE story_date BETWEEN ? AND ?", [d - timedelta(days=6), d]).fetchall():
        x = json.loads(mj)
        if (x.get("late_night_sec") or 0) + ((x.get("phone") or {}).get("late_night_sec") or 0) >= 15 * 60:
            late7 += 1
    f = {
        "screen_sec": t_.get("screen_sec", 0),
        "screen": fmt_dur(t_.get("screen_sec", 0)),
        "first_activity": m.get("first_activity_local"),
        "last_activity": m.get("last_activity_local"),
        "breaks": len(breaks),
        "break_list": [{k: b[k] for k in ("start", "end", "duration")} for b in sorted(breaks, key=lambda b: -b["sec"])[:5]],
        "longest_break": fmt_dur(max((b["sec"] for b in breaks), default=0)),
        "stretch_sec": int((longest[1] - longest[0]).total_seconds()) if longest else 0,
        "stretch": fmt_dur((longest[1] - longest[0]).total_seconds()) if longest else "0m",
        "stretch_from": tz.to_local(longest[0]).strftime("%H:%M") if longest else None,
        "stretch_to": tz.to_local(longest[1]).strftime("%H:%M") if longest else None,
        "stretches_over_90": sum(1 for s, e in stretches if (e - s).total_seconds() >= 90 * 60),
        "after_23_sec": m.get("late_night_sec", 0),
        "after_23": fmt_dur(m.get("late_night_sec", 0)),
        "late_nights_7d": late7,
        "focus": fmt_dur(focus),
        "focus_pct": int(round(100 * focus / active)) if active else 0,
        "app_switches": m.get("app_switches", 0),
        "fragmented_hours": len(frag),
        "fragmented_at": [f"{h:02d}:00" for h in frag[:6]],
        "phone": fmt_dur(ph.get("phone_sec", 0)) if ph else None,
        "phone_sec": ph.get("phone_sec", 0),
        "pickups": ph.get("pickups") if ph else None,
        "phone_after_23_sec": ph.get("late_night_sec", 0),
        "phone_after_23": fmt_dur(ph.get("late_night_sec", 0)) if ph else None,
        "strip": m.get("strip", []),
        "phone_strip": m.get("phone_strip", []),
    }
    f["rules"] = rules(f)
    return f


def rules(f: dict) -> list[str]:
    hit = []
    if f["stretch_sec"] >= LONG_STRETCH_SEC:
        hit.append("long_stretch")
    if f["after_23_sec"] >= LATE_SEC:
        hit.append("late_night")
    if f["phone_after_23_sec"] >= LATE_SEC:
        hit.append("phone_late")
    if f["screen_sec"] >= FEW_BREAKS_SCREEN_SEC and f["breaks"] <= 1:
        hit.append("few_breaks")
    if f["fragmented_hours"] >= 2:
        hit.append("fragmented")
    hit = hit[:3]
    if not hit and f["screen_sec"] >= 3600:
        hit = ["good"]
    return hit


def llm_input(f: dict, base: dict) -> dict:
    skip = ("strip", "phone_strip", "screen_sec", "stretch_sec", "after_23_sec", "phone_sec", "phone_after_23_sec")
    return base | {"day": {k: v for k, v in f.items() if k not in skip and k != "rules" and v not in (None, [], "")},
                   "rules": [{"rule_id": r} for r in f["rules"]],
                   # the rules' own thresholds, so the words may name them
                   "thresholds": {"late_night_from": "23:00", "break_min": 5, "suggested_break_every_min": 90, "long_stretch_min": 120,
                                  "late_min": 30, "switches_per_busy_hour": FRAGMENTED_SWITCHES}}


def check(words: dict, inp: dict) -> list[str]:
    ids = {r["rule_id"] for r in inp["rules"]}
    errs = id_errors(words.get("suggestions", []), "rule_id", ids, "suggestions") + text_errors(words, inp)
    if ids - {s.get("rule_id") for s in words.get("suggestions", [])}:
        errs.append(f"suggestions: one per rule, missing {sorted(ids - {s.get('rule_id') for s in words.get('suggestions', [])})}")
    blob = " ".join([words.get("reflection", "")] + [s.get("text", "") for s in words.get("suggestions", [])])
    m = PREACHY.search(blob)
    if m:
        errs.append(f"too preachy: {m.group(0)!r}; offer, do not order")
    return errs


def template(f: dict, lang: str, soften: bool) -> dict:
    kw = {k: f.get(k) for k in ("stretch", "after_23", "breaks", "fragmented_hours", "phone_after_23", "screen", "focus_pct")}
    sugg = [{"rule_id": r, "text": t(f"b.{r}", lang, **kw)} for r in f["rules"]]
    return {"reflection": t("b.reflect_soft" if soften else "b.reflect", lang, **kw), "suggestions": sugg}


def fake(inp: dict) -> dict:
    return {"reflection": "A day with a rhythm of its own (fake storyteller).",
            "suggestions": [{"rule_id": r["rule_id"], "text": "A gentle idea from the fake storyteller."} for r in inp["rules"]]}
