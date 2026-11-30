"""Deterministic template episode (fallback when the LLM is unavailable, refused
or fails validation twice). Built only from the narrator input, so it passes
the same fact validator. Readable and a little playful, in all three voices."""

from __future__ import annotations

KICKERS = {
    "roast": {
        "setup": "Act I · The plan",
        "spiral": "Act II · The spiral",
        "interlude": "Interlude · The disappearance",
        "turn": "Act III · The turn",
        "breakthrough": "Act IV · The breakthrough",
        "post_credits": "Post-credits scene",
    },
    "coach": {
        "setup": "Warm-up",
        "spiral": "The detour",
        "interlude": "The reset",
        "turn": "Deep work",
        "breakthrough": "The win",
        "post_credits": "Overtime",
    },
    "noir": {
        "setup": "Exhibit A · The plan",
        "spiral": "Exhibit B · The lead that went nowhere",
        "interlude": "The long silence",
        "turn": "The break in the case",
        "breakthrough": "The confession",
        "post_credits": "After hours",
    },
}

HEADINGS = {
    "setup": "A person with a plan",
    "spiral": "Just one more tab",
    "interlude": "Gone, not forgotten",
    "turn": "The comeback",
    "breakthrough": "Something new on screen",
    "post_credits": "Just checking something",
}


def _first(lst, default=""):
    return lst[0] if lst else default


def _act(b: dict, voice: str) -> dict:
    r = b["receipts"]
    t = b["type"]
    app = r.get("primary_app") or _first(b.get("apps"), "the computer")
    title = _first(b.get("titles"))
    quoted = f' A window called "{title}" kept you company.' if title else ""
    receipts: list[str] = []
    hl: list[str] = []
    if t == "setup":
        p = [f"The day started at {r['start']} in {app}.{quoted}", f"You stayed with it until {r['end']}: {r['active']} of focus before the world got a word in."]
        hl = [f"{r['active']} of focus"]
        receipts = [f"{app} {r['active']}"] + ([f"{r['app_switches']} app switches"] if r["app_switches"] else [])
    elif t == "spiral" and "pages" in r:
        sites = ", ".join(r.get("top_sites", [])[:3])
        p = [
            f"At {r['start']} Chrome opened \"to look one thing up\". By {r['end']} you had visited {r['pages']} pages on {r['sites']} sites"
            + (f", including {sites}." if sites else "."),
            "Research, technically.",
        ]
        hl = [f"{r['pages']} pages on {r['sites']} sites"]
        receipts = [f"{r['pages']} pages in {r['duration']}", f"{r['sites']} sites"]
    elif t == "spiral" and r.get("device") == "phone":
        apps = ", ".join(r.get("top_phone_apps", [])[:3])
        p = [
            f"At {r['start']} the phone came out \"for a minute\". By {r['end']} it had taken {r['phone_time']}"
            + (f", mostly {apps}." if apps else "."),
            "The computer was off duty. The thumb was not.",
        ]
        hl = [f"{r['phone_time']}"]
        receipts = [f"phone {r['phone_time']}"]
    elif t == "spiral":
        p = [
            f"From {r['start']} to {r['end']} the apps took turns: {r['app_switches']} switches across {r['apps_involved']} apps, and no stay longer than {r['longest_stay']}.",
            "Busy is not the same as moving, but it does burn calories.",
        ]
        hl = [f"{r['app_switches']} switches"]
        receipts = [f"{r['app_switches']} switches in {r['duration']}"]
    elif t == "interlude":
        p = [
            f"At {r['start']} the screen went quiet. The last thing on it was {r['last_app_before']}.",
            f"You came back at {r['end']}, {r['duration']} later, and went straight to {r['first_app_after']}. PipeStory does not know where you went. That part is yours.",
        ]
        hl = [f"{r['duration']} later"]
        receipts = [f"away {r['duration']}"]
        if r.get("phone_during"):
            p.append(f"Well, almost: the phone was busy for {r['phone_during']} of it ({', '.join(r.get('phone_apps', []))}).")
            receipts.append(f"phone {r['phone_during']}")
    elif t == "turn":
        p = [
            f"At {r['start']} something changed. You opened {app} and did not let go until {r['end']}.",
            f"{r['active']} of focus in one arc, the longest of the day.",
        ]
        hl = [f"{r['active']} of focus"]
        receipts = [f"{app} {r['active']}", f"{r['app_switches']} app switches"]
    elif t == "breakthrough" and "new_file" in r:
        p = [
            f"At {r['start']} a new name appeared on screen: \"{r['new_file']}\" in {r['app']}.",
            f"You spent {r['time_on_file']} with it. New files are how progress leaves fingerprints.",
        ]
        hl = [f"\"{r['new_file']}\""]
        receipts = [f"{r['new_file']} {r['time_on_file']}"]
    elif t == "breakthrough":
        p = [
            f"The long arc that started at {r['peak_arc_start']} ended at {r['peak_arc_end']}: {r['peak_arc_active']} in {app}.",
            "Whatever you were wrestling with, you wrestled it for real.",
        ]
        hl = [f"{r['peak_arc_active']} in {app}"]
        receipts = [f"{app} {r['peak_arc_active']}"]
    elif t == "post_credits":
        p = [
            f"Most stories end at the victory. Yours had a post-credits scene: {r['after_23_time']} after 23:00, from {r['start']} until {r['last_activity']}.",
            "PipeStory files this under today, because your day ends at 04:00, not at midnight. Nice try.",
        ]
        hl = [f"{r['after_23_time']} after 23:00"]
        receipts = [f"after 23:00 {r['after_23_time']}"]
        if r.get("phone_after_23"):
            receipts.append(f"phone after 23:00 {r['phone_after_23']}")
    else:
        p = [f"From {r.get('start')} to {r.get('end')}, the day carried on."]
    return {
        "beat_id": b["beat_id"],
        "kicker": KICKERS.get(voice, KICKERS["roast"])[t],
        "heading": HEADINGS[t],
        "paragraphs": p,
        "highlights": [h for h in hl if any(h in x for x in p)],
        "receipts": receipts,
    }


def template_episode(inp: dict) -> dict:
    voice = inp.get("voice", "roast")
    beats = inp.get("beats", [])
    day = inp.get("day", {})
    cast = inp.get("cast", [])
    prev = inp.get("previous_episodes", [])
    by_id = {b["beat_id"]: b for b in beats}
    strongest = by_id.get(inp.get("strongest_beat_id") or "") or (beats[0] if beats else None)
    quiet = inp.get("quiet_day") or not beats

    recent = inp.get("recent_notes") or []
    if prev:
        p = prev[0]
        previously = f"Last time, in \"{p['title']}\": {p.get('dek') or 'the story went on'}"
        promise = next((x for n in recent[:1] for x in n.get("promises", [])), None)
        if promise:
            previously += f" And you promised: \"{promise}\""
    else:
        previously = "This is the pilot. Every story has to start somewhere, and yours starts here."

    roles = {}
    for c in cast:
        if c["role"] in ("villain", "temptation", "sidekick") and c["role"] not in roles:
            roles[c["role"]] = c
    lines = {
        "villain": "kept pulling you back",
        "temptation": "always one click away",
        "sidekick": "there for you all day",
    }
    out_cast = [{"cast_id": "you", "name": "You", "role": "hero", "line": inp.get("profile", {}).get("role") or "the main character"}]
    for role in ("villain", "temptation", "sidekick"):
        if role in roles:
            c = roles[role]
            out_cast.append({"cast_id": c["cast_id"], "name": c["name"], "role": role, "line": lines[role]})

    if quiet:
        acts = [_act(b, voice) for b in beats[:1]]
        first = beats[0]["start"] if beats else None
        hook = (
            f"At {first} the screen caught a glimpse of you, and then you were gone. The screen only saw the edges of today."
            if first
            else "The screen only saw the edges of today. Whatever happened, it happened somewhere else."
        )
        title = "The Edges of Today"
        dek = "A quiet day on screen. The rest of the story is yours to tell."
        nxt = {
            "heading": "What happened off screen?",
            "body": "Add a voice or text note and tomorrow's episode will know what the screen missed.",
            "prediction": "My prediction: the best part of today never touched a keyboard.",
        }
        learned = ["Some days belong to the world away from the screen, and that is a good thing."]
        notes = inp.get("notes_today") or []
        if notes:
            n = notes[-1]
            feel = {"positive": "and it sounded like a good one", "negative": "and it sounded like a hard one", "mixed": "and it sounded like a bit of everything"}.get(n.get("mood") or "", "")
            hook = f"At {n['time']} you told the story yourself, {feel}. The screen only saw the edges of today.".replace(", .", ".")
            dek = "A quiet day on screen, told in your own words."
            title = "In Your Own Words"
            promise = next((p for x in notes for p in x.get("promises", [])), None)
            if promise:
                nxt = {"heading": "A promise on the record", "body": f"You said: \"{promise}\" Tomorrow's episode will check.", "prediction": "My prediction: you keep it, and the screen gets to watch this time."}
            learned = ["When the screen is quiet, your own words carry the story."]
    else:
        acts = [_act(b, voice) for b in beats]
        s = strongest
        r = s["receipts"]
        moment = {
            "setup": f"At {r['start']} you sat down with {r.get('primary_app', 'a plan')} and a plan.",
            "spiral": (
                f"At {r['start']} the phone came out for a minute."
                if r.get("device") == "phone"
                else f"At {r['start']} you opened Chrome to look one thing up."
                if "pages" in r
                else f"At {r['start']} the apps started taking turns."
            ),
            "interlude": f"At {r['start']} the screen went quiet.",
            "turn": f"At {r['start']} you opened {r.get('primary_app', 'your editor')} and the day turned.",
            "breakthrough": f"At {r['start']} something new appeared on screen.",
            "post_credits": f"At {r['start']} most people were winding down. You were not.",
        }[s["type"]]
        hook = f"{moment} This is the story of how the day got there, and what happened next."
        titles = {
            "setup": "A Person With a Plan",
            "spiral": "The Tab That Ate the Morning" if (r.get("start", "12:00") < "12:00") else "The Tab That Ate the Afternoon",
            "interlude": "The Disappearance",
            "turn": "The Comeback",
            "breakthrough": "Something New on Screen",
            "post_credits": "Just Checking Something",
        }
        title = titles[s["type"]]
        st = day.get("screen_time")
        dek = f"{st} on screen, and a story hiding in it." if st else "A day on screen, and a story hiding in it."
        villain = roles.get("villain", {}).get("name")
        goal = inp.get("profile", {}).get("weekly_goal")
        nxt = {
            "heading": f"Will {villain} strike again?" if villain else "What happens next?",
            "body": (f"Your goal this week: {goal}. " if goal else "") + "The cast is assembled and the story continues tomorrow.",
            "prediction": "My prediction: at least one tab you did not need, and one win you did.",
        }
        longest = day.get("longest_focus")
        learned = [f"Your longest focus today was {longest}." if longest else "You keep coming back, which is most of the job."]

    return {
        "episode_no": inp["episode_no"],
        "dek": dek,
        "hook": hook,
        "previously_on": previously,
        "cast": out_cast,
        "acts": acts,
        "next_time": nxt,
        "learned": learned,
        "title": title,
    }
