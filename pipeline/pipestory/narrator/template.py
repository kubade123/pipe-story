"""Deterministic template episode (fallback when the LLM is unavailable, refused
or fails validation twice). Built only from the narrator input, so it passes
the same fact validator. Readable and a little playful, in all three voices and
in every story language: the words come from `story.template` of the language's
translation file (pipestory/locales/<code>.json), the numbers from INPUT."""

from __future__ import annotations

import re
from datetime import date

from .. import i18n


def _first(lst, default=""):
    return lst[0] if lst else default


def kickers(voice: str, lang: str) -> dict:
    """Kickers of a built-in voice; custom souls get the roast set (a TV recap)."""
    k = i18n.get("story.template.kickers", lang)
    return k.get(voice) or k["roast"]


def _act(b: dict, voice: str, lang: str) -> dict:
    T = i18n.translator(lang)
    r = b["receipts"]
    t = b["type"]
    app = r.get("primary_app") or _first(b.get("apps"), T("story.template.the_computer"))
    title = _first(b.get("titles"))
    quoted = T("story.template.window_called", title=title) if title else ""
    receipts: list[str] = []
    hl: list[str] = []
    P = "story.template.act."
    if t == "setup":
        p = [T(P + "setup_1", start=r["start"], app=app) + quoted, T(P + "setup_2", end=r["end"], active=r["active"])]
        hl = [T(P + "focus_hl", active=r["active"])]
        receipts = [f"{app} {r['active']}"] + ([T(P + "switches_chip", n=r["app_switches"])] if r["app_switches"] else [])
    elif t == "spiral" and "pages" in r:
        sites = ", ".join(r.get("top_sites", [])[:3])
        p = [
            T(P + "rabbit_1", start=r["start"], end=r["end"], pages=r["pages"], sites=r["sites"])
            + (T(P + "rabbit_including", list=sites) if sites else "."),
            T(P + "rabbit_2"),
        ]
        hl = [T(P + "rabbit_hl", pages=r["pages"], sites=r["sites"])]
        receipts = [T(P + "rabbit_chip", pages=r["pages"], duration=r["duration"]), T(P + "sites_chip", sites=r["sites"])]
    elif t == "spiral" and r.get("device") == "phone":
        apps = ", ".join(r.get("top_phone_apps", [])[:3])
        p = [
            T(P + "phone_1", start=r["start"], end=r["end"], time=r["phone_time"]) + (T(P + "phone_mostly", list=apps) if apps else "."),
            T(P + "phone_2"),
        ]
        hl = [f"{r['phone_time']}"]
        receipts = [T(P + "phone_chip", time=r["phone_time"])]
    elif t == "spiral":
        p = [
            T(P + "switch_1", start=r["start"], end=r["end"], n=r["app_switches"], apps=r["apps_involved"], longest=r["longest_stay"]),
            T(P + "switch_2"),
        ]
        hl = [T(P + "switch_hl", n=r["app_switches"])]
        receipts = [T(P + "switch_chip", n=r["app_switches"], duration=r["duration"])]
    elif t == "interlude":
        p = [
            T(P + "away_1", start=r["start"], app=r["last_app_before"]),
            T(P + "away_2", end=r["end"], duration=r["duration"], app=r["first_app_after"]),
        ]
        hl = [T(P + "away_hl", duration=r["duration"])]
        receipts = [T(P + "away_chip", duration=r["duration"])]
        if r.get("phone_during"):
            p.append(T(P + "away_phone", time=r["phone_during"], apps=", ".join(r.get("phone_apps", []))))
            receipts.append(T(P + "phone_chip", time=r["phone_during"]))
    elif t == "turn":
        p = [T(P + "turn_1", start=r["start"], app=app, end=r["end"]), T(P + "turn_2", active=r["active"])]
        hl = [T(P + "focus_hl", active=r["active"])]
        receipts = [f"{app} {r['active']}", T(P + "switches_chip", n=r["app_switches"])]
    elif t == "breakthrough" and "new_file" in r:
        p = [T(P + "file_1", start=r["start"], file=r["new_file"], app=r["app"]), T(P + "file_2", time=r["time_on_file"])]
        hl = [f"\"{r['new_file']}\""]
        receipts = [f"{r['new_file']} {r['time_on_file']}"]
    elif t == "breakthrough":
        p = [T(P + "arc_1", start=r["peak_arc_start"], end=r["peak_arc_end"], active=r["peak_arc_active"], app=app), T(P + "arc_2")]
        hl = [T(P + "arc_hl", active=r["peak_arc_active"], app=app)]
        receipts = [f"{app} {r['peak_arc_active']}"]
    elif t == "post_credits":
        p = [T(P + "late_1", time=r["after_23_time"], start=r["start"], last=r["last_activity"]), T(P + "late_2")]
        hl = [T(P + "late_hl", time=r["after_23_time"])]
        receipts = [T(P + "late_chip", time=r["after_23_time"])]
        if r.get("phone_after_23"):
            receipts.append(T(P + "late_phone_chip", time=r["phone_after_23"]))
    else:
        p = [T(P + "other", start=r.get("start"), end=r.get("end"))]
    # 0.13: the owner's own pictures, by their caption (the only thing the storyteller knows)
    for op in b.get("owner_photos") or []:
        p.append(T(P + "owner_photo", time=op["time"], caption=op["caption"]) if op.get("time") else T(P + "owner_photo_untimed", caption=op["caption"]))
    return {
        "beat_id": b["beat_id"],
        "kicker": kickers(voice, lang)[t],
        "heading": i18n.get("story.template.headings", lang)[t],
        "paragraphs": p,
        "highlights": [h for h in hl if any(h in x for x in p)],
        "receipts": receipts,
    }


def _list(items, fmt) -> str:
    return ", ".join(fmt(x) for x in items)


def _lens(lens: dict, lang: str) -> dict:
    """One lens from its facts alone (the same facts the storyteller gets), no guesses."""
    T = i18n.translator(lang)
    lid, f = lens["lens_id"], lens["facts"]
    LQ = "story.template.lens." + lid + "."
    parts_l = i18n.get("story.template.lens.parts", lang)
    short = i18n.get("story.template.lens.parts_short", lang)
    p: list[str] = []
    chips: list[str] = []
    U = lambda unit, n: i18n.t(f"story.template.lens.units.{unit}", lang, count=n)  # noqa: E731 - "1 app switch" / "4 app switches"
    if lid == "energy":
        rows = {r["part"]: r for r in f["parts"]}
        sh = rows[f["sharpest_part"]]
        p.append(T(LQ + ("sharp_app" if sh.get("focus_app") else "sharp"), part=parts_l[sh["part"]], focus=sh["longest_focus"], app=sh.get("focus_app", ""), switches=U("switches", sh["app_switches"])))
        if f.get("fading_part"):
            fd = rows[f["fading_part"]]
            p.append(T(LQ + "fading", part=parts_l[fd["part"]], focus=fd["longest_focus"], switches=U("switches", fd["app_switches"])))
        else:
            p.append(T(LQ + "even"))
        chips = [f"{short[r['part']]} {r['active']}" for r in f["parts"]][:4]
    elif lid == "avoidance":
        t = f.get("temptation")
        if t and (t.get("visits") or t.get("time")):
            key = "tempt_both" if t.get("visits") and t.get("time") else "tempt_visits" if t.get("visits") else "tempt_time"
            p.append(T(LQ + key, name=t["name"], visits=U("visits", t["visits"]) if t.get("visits") else "", time=t.get("time", "")))
        if f.get("came_back_to"):
            p.append(T(LQ + "came_back", name=f["came_back_to"]["name"], returns=U("stretches", f["came_back_to"]["returns"])))
        for h in f.get("most_repeated_switches", [])[:2]:
            p.append(T(LQ + "hop", **{"from": h["from"], "to": h["to"], "times": U("times", h["times"])}))
        for a in f.get("away_stretches", [])[:1]:
            p.append(T(LQ + "away", **{"from": a["from"], "to": a["to"], "length": a.get("length") or ""}))
        if f.get("quick_peeks"):
            p.append(T(LQ + "quick", n=U("quick", f["quick_peeks"])))
        chips = [x for x in (f"{t['name']} {t['visits']}x" if t and t.get("visits") else "",) if x]
    elif lid == "patterns":
        p.append(T(LQ + "intro", days=f["days_compared"]))
        what, verdict = i18n.get(LQ + "what", lang), i18n.get(LQ + "verdict", lang)
        for r in f["compared"]:
            p.append(T(LQ + "row", what=what[r["what"]], today=r["today"], usual=r["usual"], verdict=verdict[r["vs_usual"]]))
        for k, key in (("first_activity", "first"), ("last_activity", "last")):
            if f.get(k):
                p.append(T(LQ + key, today=f[k]["today"], usual=f[k]["usual"]))
        chips = [f"{what[r['what']]} {r['today']}" for r in f["compared"]][:3]
    elif lid == "small_wins":
        for w in f["wins"]:
            kind = w["kind"]
            args = {k: v for k, v in w.items() if k != "kind"}
            if kind == "calmer_switching":
                args["app_switches"] = U("switches", args["app_switches"])
            if kind == "several_long_arcs":
                args["arcs"] = U("arcs", args["arcs"])
            p.append(T(LQ + kind, **args))
    elif lid == "influences":
        if f.get("apps"):
            p.append(T(LQ + "apps", list=_list(f["apps"], lambda a: f"{a['name']} {a['time']}")))
        if f.get("sites"):
            p.append(T(LQ + "sites", list=", ".join(f["sites"])))
        if f.get("phone_apps"):
            p.append(T(LQ + "phone", list=_list(f["phone_apps"], lambda a: f"{a['name']} {a['time']}")))
        m = f.get("music")
        if m and m.get("listened"):
            p.append(T(LQ + ("music_artist" if m.get("top_artist") else "music"), listened=m["listened"], artist=m.get("top_artist", "")))
        if f.get("voice_notes_at"):
            p.append(T(LQ + "notes", times=", ".join(f["voice_notes_at"])))
        chips = [f"{a['name']} {a['time']}" for a in f.get("apps", [])][:3]
    elif lid == "zoom_out":
        p.append(T(LQ + "week", weekday_no=f["weekday_no"], days=U("days", f["days_with_data_this_week"]), screen=f["week_screen_time"]))
        if f.get("weekly_goal"):
            p.append(T(LQ + "goal", goal=f["weekly_goal"], focus=f["today_longest_focus"]))
        if f.get("today_was_best_focus_of_week"):
            p.append(T(LQ + "best"))
        elif f.get("best_other_focus_this_week"):
            p.append(T(LQ + "other", best=f["best_other_focus_this_week"]))
        chips = [f["week_screen_time"]]
    return {
        "lens_id": lid,
        "heading": i18n.get("story.template.lens.headings", lang)[lid],
        "paragraphs": [" ".join(p[:2])] + ([" ".join(p[2:])] if len(p) > 2 else []) if lid in ("energy", "avoidance") else [" ".join(p)],
        "receipts": [c for c in chips if c][:4],
    }


def _own_words(inp: dict, lang: str) -> list[dict]:
    """The person's own words, quoted as written (first sentence of a note, a photo's caption)
    with a plain, true reply. Nothing is added to what they said."""
    T = i18n.translator(lang)
    out = []
    for n in (inp.get("notes_today") or [])[:2]:
        text = " ".join((n.get("text") or "").split())
        first = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0][:200].strip()
        if len(first.split()) >= 3:
            out.append({"source": "note", "quote": first, "reply": T("story.template.lens.words.reply_note")})
    for b in inp.get("beats") or []:
        for ph in (b.get("owner_photos") or [])[:1]:
            cap = " ".join((ph.get("caption") or "").split())[:200]
            if len(cap.split()) >= 3 and len(out) < 4:
                out.append({"source": "photo", "quote": cap, "reply": T("story.template.lens.words.reply_photo")})
    return out[:3]


def template_episode(inp: dict) -> dict:
    voice = inp.get("voice", "roast")
    lang = inp.get("language") or "en"
    T = i18n.translator(lang)
    beats = inp.get("beats", [])
    day = inp.get("day", {})
    cast = inp.get("cast", [])
    prev = inp.get("previous_episodes", [])
    by_id = {b["beat_id"]: b for b in beats}
    strongest = by_id.get(inp.get("strongest_beat_id") or "") or (beats[0] if beats else None)
    quiet = inp.get("quiet_day") or not beats
    Q = "story.template."

    recent = inp.get("recent_notes") or []
    if prev:
        p = prev[0]
        if (p.get("language") or "en") == lang:
            previously = T(Q + "previously", title=p["title"], dek=p.get("dek") or T(Q + "story_went_on"))
        else:  # never quote an episode written in another language
            previously = T(Q + "previously_other", n=p["episode_no"])
        promise = next((x for n in recent[:1] for x in n.get("promises", [])), None)
        if promise:
            previously += T(Q + "and_you_promised", promise=promise)
    else:
        previously = T(Q + "pilot")

    roles = {}
    for c in cast:
        if c["role"] in ("villain", "temptation", "sidekick") and c["role"] not in roles:
            roles[c["role"]] = c
    lines = i18n.get(Q + "cast_lines", lang)
    out_cast = [{"cast_id": "you", "name": T(Q + "you"), "role": "hero", "line": inp.get("profile", {}).get("role") or T(Q + "main_character")}]
    for role in ("villain", "temptation", "sidekick"):
        if role in roles:
            c = roles[role]
            out_cast.append({"cast_id": c["cast_id"], "name": c["name"], "role": role, "line": lines[role]})

    if quiet:
        acts = [_act(b, voice, lang) for b in beats[:1]]
        first = beats[0]["start"] if beats else None
        hook = T(Q + "quiet.hook_seen", time=first) if first else T(Q + "quiet.hook")
        title = T(Q + "quiet.title")
        dek = T(Q + "quiet.dek")
        nxt = {"heading": T(Q + "quiet.next_heading"), "body": T(Q + "quiet.next_body"), "prediction": T(Q + "quiet.prediction")}
        learned = [T(Q + "quiet.learned")]
        notes = inp.get("notes_today") or []
        if notes:
            n = notes[-1]
            feel = i18n.get(Q + "quiet.feel", lang).get(n.get("mood") or "", "")
            hook = T(Q + "quiet.hook_note", time=n["time"], feel=feel).replace(", .", ".").replace(" .", ".")
            dek = T(Q + "quiet.note_dek")
            title = T(Q + "quiet.note_title")
            promise = next((p for x in notes for p in x.get("promises", [])), None)
            if promise:
                nxt = {"heading": T(Q + "quiet.promise_heading"), "body": T(Q + "quiet.promise_body", promise=promise), "prediction": T(Q + "quiet.promise_prediction")}
            learned = [T(Q + "quiet.note_learned")]
    else:
        acts = [_act(b, voice, lang) for b in beats]
        s = strongest
        r = s["receipts"]
        M = Q + "moment."
        moment = {
            "setup": lambda: T(M + "setup", start=r["start"], app=r.get("primary_app") or T(M + "a_plan")),
            "spiral": lambda: (
                T(M + "phone", start=r["start"])
                if r.get("device") == "phone"
                else T(M + "chrome", start=r["start"])
                if "pages" in r
                else T(M + "switch", start=r["start"])
            ),
            "interlude": lambda: T(M + "interlude", start=r["start"]),
            "turn": lambda: T(M + "turn", start=r["start"], app=r.get("primary_app") or T(M + "your_editor")),
            "breakthrough": lambda: T(M + "breakthrough", start=r["start"]),
            "post_credits": lambda: T(M + "post_credits", start=r["start"]),
        }[s["type"]]()
        hook = f"{moment} {T(Q + 'hook_tail')}"
        titles = i18n.get(Q + "titles", lang)
        if s["type"] == "spiral":
            title = titles["spiral_morning"] if r.get("start", "12:00") < "12:00" else titles["spiral_afternoon"]
        else:
            title = titles[s["type"]]
        st = day.get("screen_time")
        dek = T(Q + "dek", time=st) if st else T(Q + "dek_plain")
        villain = roles.get("villain", {}).get("name")
        goal = inp.get("profile", {}).get("weekly_goal")
        nxt = {
            "heading": T(Q + "next_villain", villain=villain) if villain else T(Q + "next_plain"),
            "body": (T(Q + "goal", goal=goal) + " " if goal else "") + T(Q + "next_body"),
            "prediction": T(Q + "prediction"),
        }
        # a bet the data can settle tomorrow: screen time or the first activity, by the day's parity
        screen_min = day.get("screen_min") or 0
        date_ = date.fromisoformat(inp["story_date"])
        if day.get("first_activity") and screen_min >= 60 and date_.toordinal() % 2:
            nxt |= {"prediction": T(Q + "bet.start_earlier"), "bet": {"kind": "start_earlier"}}
        elif screen_min >= 60:
            nxt |= {"prediction": T(Q + "bet.screen_less"), "bet": {"kind": "screen_less"}}
        longest = day.get("longest_focus")
        learned = [T(Q + "learned_focus", time=longest) if longest else T(Q + "learned_plain")]

    ep = {
        "episode_no": inp["episode_no"],
        "dek": dek,
        "hook": hook,
        "previously_on": previously,
        "cast": out_cast,
        "acts": acts,
    }
    words = _own_words(inp, lang)
    if words:
        ep["in_your_words"] = words
    lenses = [_lens(x, lang) for x in inp.get("lenses") or []]
    if lenses:
        ep["lenses"] = lenses
        ep["question"] = T(f"story.template.lens.question.{lenses[0]['lens_id']}")
    ep |= {"next_time": nxt, "learned": learned, "title": title}
    return to_gue_lo(ep) if inp.get("register") == "gue-lo" else ep


_NOT_MU = {"ilmu", "temu", "jamu", "ramu", "bertemu", "menemu", "kalbu", "sumu", "lemu", "satu"}
_NOT_KU = {"aku", "buku", "kuku", "laku", "saku", "paku", "suku", "beku", "baku", "kaku", "laku", "tunggu", "minggu", "ragu"}


def _gl(text: str) -> str:
    import re  # noqa: PLC0415

    t = re.sub(r"\bKamu\b", "Lo", re.sub(r"\bkamu\b", "lo", text))
    t = re.sub(r"\bAku\b", "Gue", re.sub(r"\baku\b", "gue", t))
    t = re.sub(r"\b(\w{3,})mu\b", lambda m: m.group(0) if m.group(0).lower() in _NOT_MU else f"{m.group(1)} lo", t)
    return re.sub(r"\b(\w{3,})ku\b", lambda m: m.group(0) if m.group(0).lower() in _NOT_KU else f"{m.group(1)} gue", t)


def to_gue_lo(v):
    """The template in the gue/lo register (one register per episode)."""
    if isinstance(v, str):
        return _gl(v)
    if isinstance(v, list):
        return [to_gue_lo(x) for x in v]
    if isinstance(v, dict):
        return {k: (x if k in ("beat_id", "cast_id", "role", "lens_id", "source") else to_gue_lo(x)) for k, x in v.items()}
    return v
