"""Narrator engine (PRD §4, FR-06/07/10/14).

gold_daily_metrics + silver_story_beats + cast + last 7 episodes + profile
  -> narrator input (scrubbed, gold-level only)
  -> LLM (or template) -> JSON schema + fact validator (one retry)
  -> gold_episodes, episodes/*.json (for the app), stories/*.md, toast.

The exact payload of every run is written to logs/prompts/<date>/ before
anything is sent, so the owner can inspect what would leave the machine."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from .. import db, i18n, parts
from .. import souls as soulmod
from ..config import Config, Paths
from ..ingest import now_utc
from ..scrub import Scrubber
from .. import lenses as lensmod
from ..timeutil import fmt_utc, parse_utc
from ..story import fmt_dur, load_beats, load_cast, minutes
from . import facts, render
from .providers import LLMSettings, ProviderError, make_provider, parse_json_text
from .template import template_episode

PROMPTS = Path(__file__).parent / "prompts"
SCHEMA_PATH = Path(__file__).parent / "episode.schema.json"
VOICES = ("roast", "coach", "noir")
QUIET_DAY_SEC = 3600
DEPTHS = ("standard", "deep")  # ~6 min read / "Go deeper" ~10 min
DEEP_MAX_TOKENS, DEEP_TIMEOUT = 40000, 420.0
MAX_CAST = 10


class EpisodeError(Exception):
    pass


def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _prompt_file(name: str) -> tuple[str, str]:
    raw = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    head, _, body = raw.partition("\n---\n")
    version = head.split(":", 1)[1].strip() if head.startswith("version:") else name
    return body.strip(), version


REGISTERS = ("aku-kamu", "gue-lo")


def register(cfg: Config | None, home: Path | None = None) -> str:
    """`[narrator] id_register`: how the Roast voice talks in Indonesian. "auto" (the
    default): gue/lo when the owner's own style sample says "gue", else aku/kamu."""
    r = str(((cfg.narrator if cfg else None) or {}).get("id_register") or "auto").lower()
    if r in REGISTERS:
        return r
    from .. import style as stylemod  # noqa: PLC0415

    sample = stylemod.load(home, "id")
    return "gue-lo" if sample and stylemod.card(sample).get("self") == "gue" else "aku-kamu"


def episode_register(cfg: Config, home: Path | None, voice: str, lang: str, st: dict | None) -> str | None:
    """The ONE register of an Indonesian episode (every field, every act), picked once:
    Roast with an explicit setting -> that; the owner's style sample -> its pronouns;
    Roast on "auto" without a sample -> aku/kamu; everyone else -> aku/kamu."""
    if lang != "id":
        return None
    explicit = str(((cfg.narrator or {}).get("id_register") or "auto")).lower()
    if voice == "roast" and explicit in REGISTERS:
        return explicit
    if st:
        c = st.get("card") or {}
        return "gue-lo" if c.get("self") == "gue" or c.get("address") == "lo" else "aku-kamu"
    return register(cfg, home) if voice == "roast" else "aku-kamu"


def owner_style(home: Path | None, cfg: Config, voice: str, lang: str) -> dict | None:
    """The owner's style card and excerpts for this storyteller and language, or None."""
    from .. import style as stylemod  # noqa: PLC0415

    if not home or not stylemod.applies(home, voice):
        return None
    name = (cfg.profile or {}).get("name")
    return stylemod.for_prompt(home, lang, Scrubber(cfg.internal_hostnames), [name] if name else [])


def system_prompt(
    voice: str, lang: str = "en", soul: "soulmod.Soul | None" = None, scrub=None, reg: str = "aku-kamu", style: dict | None = None, music: bool = False,
    health: bool = False, calendar: bool = False
) -> tuple[str, str]:
    """base rules + the voice (a built-in voice file, or the owner's soul in a
    delimited block) + the story language's rules (from its translation file) + that
    language's guidance and tone examples for the built-in voice."""
    base, bv = _prompt_file("base")
    if soul is not None:
        v, vv = soulmod.prompt_section(soul, scrub)
    else:
        v, vv = _prompt_file(voice)
    parts = [base, v, i18n.get("narrator.rules", lang)]
    lv = i18n.get("narrator.version", lang)
    guide = (i18n.get("narrator.voices", lang) or {}).get(voice, "") if soul is None else ""
    if guide:
        parts.append(guide)
    if lang == "id" and reg == "gue-lo" and i18n.get("narrator.register_gue_lo", lang):
        parts.append(i18n.get("narrator.register_gue_lo", lang))
        lv += "+gue-lo"
    elif lang == "id" and i18n.get("narrator.register_aku_kamu", lang):
        parts.append(i18n.get("narrator.register_aku_kamu", lang))
    if style:
        from .. import style as stylemod  # noqa: PLC0415

        parts.append(stylemod.prompt_section(style, voice if soul is None else "soul"))
        lv += "+style"
    if music:
        # 0.15: only when INPUT has a soundtrack ([music] show = "story"); otherwise the
        # storyteller hears nothing about music
        mtext, mv = _prompt_file("music")
        parts.append(mtext)
        lv += f"+{mv}"
    if health:  # only when INPUT has sleep or steps ([health] phone = true)
        htext, hv = _prompt_file("health")
        parts.append(htext)
        lv += f"+{hv}"
    if calendar:  # only when INPUT has calendar events ([calendar] on = true)
        ctext, cv = _prompt_file("calendar")
        parts.append(ctext)
        lv += f"+{cv}"
    return "\n\n".join(parts), f"{bv}+{vv}+{lv}"


def schema_errors(ep: dict) -> list[str]:
    import jsonschema  # noqa: PLC0415

    v = jsonschema.Draft202012Validator(load_schema())
    return [f"schema: {'/'.join(str(p) for p in e.absolute_path) or '(root)'}: {e.message}"[:300] for e in v.iter_errors(ep)]


# ------------------------------------------------------------- input -------


def episode_number(con, d: date, part: int = 1) -> int:
    """Episode N = how many story episodes come before (day D, part) in time, plus one
    (one per day before 0.17, so old numbers stay as they were)."""
    n = con.execute(
        "SELECT count(*) FROM gold_episodes WHERE mode = 'story' AND (story_date < ? OR (story_date = ? AND part < ?))", [d, d, part]
    ).fetchone()[0]
    return int(n) + 1


def window_metrics(m: dict, beats: list[dict], cfg: Config, d: date, w) -> dict:
    """The day's metrics cut to a part's window: the strips and the music of that span."""
    start, _ = cfg.clock.bounds(d)
    a, b = (w.start - start).total_seconds() / 60, (w.end - start).total_seconds() / 60
    inside = lambda row: row[1] > a and row[0] < b  # noqa: E731
    out = dict(m)
    out["strip"] = [r for r in m.get("strip", []) if inside(r)]
    if "phone_strip" in m:
        out["phone_strip"] = [r for r in m["phone_strip"] if inside(r)]
    mu = m.get("music") or {}
    if mu.get("tracks"):
        ids = {x["beat_id"] for x in beats}
        tr = [x for x in mu["tracks"] if x.get("beat_id") in ids]
        out["music"] = mu | {"tracks": tr, "listened_sec": sum(x["listened_sec"] for x in tr),
                             "top_artists": [x for x in mu.get("top_artists", []) if any(t["artist"] == x["artist"] for t in tr)]}
    return out


def window_day(con, cfg: Config, d: date, w, wd: str, dl: str, lang: str) -> tuple[dict, int, int]:
    """The `day` facts of a part: only numbers that can be told for the window (screen
    and phone time, first and last activity, top apps). -> (day, screen_sec, phone_sec)."""
    from ..sources.android import PC_SQL, PHONE_SQL  # noqa: PLC0415
    from ..story import app_name, phone_label  # noqa: PLC0415

    def rows(where: str):
        return con.execute(
            "SELECT app_key, state, sum(greatest(0, epoch(least(end_utc, ?)) - epoch(greatest(start_utc, ?)))), "
            "min(greatest(start_utc, ?)), max(least(end_utc, ?)) FROM silver_activity_timeline "
            f"WHERE story_date = ? AND {where} AND state IN ('active','passive') AND start_utc < ? AND end_utc > ? GROUP BY app_key, state",
            [w.end, w.start, w.start, w.end, d, w.end, w.start],
        ).fetchall()

    def summarize(rs):
        per: dict[str, int] = {}
        active = 0
        first = last = None
        for app, state, sec, lo, hi in rs:
            per[app] = per.get(app, 0) + int(sec or 0)
            if state == "active":
                active += int(sec or 0)
            first = lo if first is None or lo < first else first
            last = hi if last is None or hi > last else last
        return per, active, first, last

    hm = lambda t: cfg.clock.tz.to_local(t).strftime("%H:%M") if t else None  # noqa: E731
    pc, pc_active, pc_first, pc_last = summarize(rows(PC_SQL))
    ph, _, ph_first, ph_last = summarize(rows(PHONE_SQL))
    screen, phone = sum(pc.values()), sum(ph.values())
    day = {
        "weekday": wd,
        "date": dl,
        "day_runs": w.label(cfg),
        "covers": f"only {w.label(cfg)} of this day; other episodes tell the rest",
        "screen_time": fmt_dur(screen),
        "screen_min": minutes(screen),
        "active_time": fmt_dur(pc_active),
        "first_activity": hm(pc_first),
        "last_activity": hm(pc_last),
        "top_apps": [{"name": app_name(a), "time": fmt_dur(sec)} for a, sec in sorted(pc.items(), key=lambda x: -x[1])[:5] if sec >= 60],
    }
    if phone:
        day |= {
            "phone_time": fmt_dur(phone),
            "phone_first": hm(ph_first),
            "phone_last": hm(ph_last),
            "phone_top_apps": [{"name": phone_label(a), "time": fmt_dur(sec)} for a, sec in sorted(ph.items(), key=lambda x: -x[1])[:5] if sec >= 60],
        }
    return {k: v for k, v in day.items() if v not in (None, [], "")}, screen, phone


def date_label(d: date, lang: str = "en") -> tuple[str, str]:
    return i18n.date_label(d, lang)


def localize(v, lang: str):
    """Durations stored as '4h 40m' -> the story language ('4 jam 40 menit'), in
    every string of the narrator input (receipts, day numbers, top apps)."""
    if lang == "en":
        return v
    if isinstance(v, dict):
        return {k: localize(x, lang) for k, x in v.items()}
    if isinstance(v, list):
        return [localize(x, lang) for x in v]
    if isinstance(v, str):
        return i18n.localize_duration(v, lang, "long")
    return v


def _scrub_profile(p: dict, scrubber: Scrubber) -> dict:
    def s(v):
        if isinstance(v, str):
            return scrubber.scrub_text(v.strip())
        if isinstance(v, list):
            return [s(x) for x in v if isinstance(x, (str, int, float))]
        return v

    keys = ("name", "role", "city", "weekly_goal", "inside_jokes", "avoid_topics")
    out = {k: s(p.get(k)) for k in keys if p.get(k) not in (None, "", [])}
    out.setdefault("role", "data engineer")
    return out


def key_facts(day: dict, beats: list[dict]) -> list[str]:
    kf = []
    if day.get("screen_time"):
        kf.append(f"screen time {day['screen_time']}")
    if day.get("longest_focus"):
        kf.append(f"longest focus {day['longest_focus']} in {day.get('longest_focus_app')} from {day.get('longest_focus_start')}")
    if beats:
        b = max(beats, key=lambda b: b["strength"])
        kf.append(f"strongest beat: {b['type']} at {b['start']}")
    return kf


def build_input(
    con, cfg: Config, d: date, voice: str, episode_no: int, home: Path | None = None, lang: str = "en", soul=None, depth: str = "standard",
    part: int = 1, window=None,
) -> dict:
    row = con.execute("SELECT metrics_json FROM gold_daily_metrics WHERE story_date = ?", [d]).fetchone()
    if not row:
        raise EpisodeError(f"no gold_daily_metrics for {d}: run `pipestory run --date {d}` first")
    m = json.loads(row[0])
    scrubber = Scrubber(cfg.internal_hostnames)
    from ..sources.android import load_labels  # noqa: PLC0415

    load_labels(con)
    beats = load_beats(con, d, window)
    cast = [c for c in load_cast(con, d) if c["role"] != "extra"]
    if window:  # a part only meets the cast of its own beats
        used = {cid for b in beats for cid in b["cast_ids"]}
        cast = [c for c in cast if c["cast_id"] in used]
        m = window_metrics(m, beats, cfg, d, window)
    cast = cast[:MAX_CAST]
    t = m["totals"]
    focus = m.get("focus") or {}
    la = focus.get("longest_arc") or {}
    br = m.get("browsing") or {}
    wd, dl = date_label(d, lang)
    from ..story import app_name  # noqa: PLC0415

    day = {
        "weekday": wd,
        "date": dl,
        "day_runs": i18n.t("story.day_runs", lang, start=cfg.day_start, end=cfg.day_start),
        "late_night_from": "23:00",
        "screen_time": fmt_dur(t["screen_sec"]),
        "screen_min": minutes(t["screen_sec"]),
        "active_time": fmt_dur(t["active_sec"]),
        "first_activity": m.get("first_activity_local"),
        "last_activity": m.get("last_activity_local"),
        "app_switches": m.get("app_switches", 0),
        "focus_arcs": focus.get("arc_count", 0),
        "pages_visited": br.get("visits", 0),
        "sites_visited": br.get("distinct_domains", 0),
        "rabbit_holes": br.get("rabbit_holes", 0),
        "coverage_pct": (m.get("coverage") or {}).get("coverage_pct"),
        "top_apps": [
            {"name": app_name(a["app_key"]), "time": fmt_dur(a["active_sec"] + a["passive_sec"])}
            for a in m.get("top_apps", [])[:5]
            if a["active_sec"] + a["passive_sec"] >= 60
        ],
        "top_sites": [x["domain"] for x in br.get("top_domains", [])[:5] if x.get("domain") and not x["domain"].startswith("[")],
    }
    if la:
        day |= {
            "longest_focus": fmt_dur(la["active_sec"]),
            "longest_focus_app": app_name(la["primary_app"]),
            "longest_focus_start": la["start_local"],
            "longest_focus_end": la["end_local"],
        }
    if m.get("late_night_sec"):
        day["after_23_time"] = fmt_dur(m["late_night_sec"])
    ph = m.get("phone") or {}
    if ph.get("phone_sec"):
        # Android companion: phone time is its own number, never added to screen_time
        day |= {
            "phone_time": fmt_dur(ph["phone_sec"]),
            "phone_pickups": ph.get("pickups"),
            "phone_first": ph.get("first_local"),
            "phone_last": ph.get("last_local"),
            "phone_top_apps": [
                {"name": a["display_name"], "time": fmt_dur(a["active_sec"])} for a in ph.get("top_apps", [])[:5] if a["active_sec"] >= 60
            ],
        }
        if ph.get("late_night_sec", 0) >= 60:
            day["phone_after_23_time"] = fmt_dur(ph["late_night_sec"])
    day = {k: v for k, v in day.items() if v not in (None, [], "")}
    ph_sec = int(ph.get("phone_sec") or 0)
    screen_sec = t["screen_sec"]
    if window:
        day, screen_sec, ph_sec = window_day(con, cfg, d, window, wd, dl, lang)
        ph = {}
    prev = []
    for no, sd, title, ej in con.execute(
        "SELECT episode_no, story_date, title, episode_json FROM gold_episodes WHERE mode = 'story' "
        "AND (story_date < ? OR (story_date = ? AND part < ?)) ORDER BY story_date DESC, part DESC LIMIT 7", [d, d, part]
    ).fetchall():
        e = json.loads(ej)
        prev.append(
            {
                "lenses": [x.get("lens_id") for x in e.get("lenses") or [] if isinstance(x, dict)],
                "episode_no": no,
                "date": sd.isoformat(),
                "title": title,
                "dek": e.get("dek"),
                "language": e.get("language") or "en",
                "next_time": (e.get("next_time") or {}).get("heading"),
                "key_facts": e.get("key_facts", []),
            }
        )
    strongest = max(beats, key=lambda b: (b["strength"], -b["seq"]))["beat_id"] if beats else None
    from ..notes import for_input  # noqa: PLC0415
    from .. import photos  # noqa: PLC0415
    from ..config import data_home  # noqa: PLC0415

    notes_today, recent_notes = for_input(con, cfg, d)
    if window:
        lo, hi = (cfg.clock.tz.to_local(x).strftime("%H:%M") for x in (window.start, window.end))
        notes_today = [n for n in notes_today if lo <= n["time"] < hi or hi < lo]
    shot_hints = photos.for_input(home or data_home(), cfg, d, beats)
    from .. import myphotos  # noqa: PLC0415

    # 0.13: the owner's own pictures reach the storyteller as caption text + time only
    owner_pics = myphotos.for_input(home or data_home(), cfg, d, beats)
    moods = [n["mood"] for n in notes_today if n.get("mood")] or [n["mood"] for n in recent_notes[:1] if n.get("mood")]
    soften = voice == "roast" and bool(moods) and moods[-1] in ("negative", "mixed")
    extra = {}
    if notes_today:
        extra["notes_today"] = notes_today
    if recent_notes:
        extra["recent_notes"] = recent_notes
    from .. import todos  # noqa: PLC0415

    kept = todos.kept_for_input(home or data_home(), d)  # promises kept yesterday; never the missed ones
    if kept:
        extra["kept_promises"] = kept
    if soften:
        extra["soften"] = True
    from .. import feedback, ratings  # noqa: PLC0415

    feedback.apply_inbox(home or data_home())  # a phone's rating counts
    if fb := ratings.hint(home or data_home(), d):  # codes and counts only, never the owner's words
        extra["feedback"] = fb
    profile = _scrub_profile(cfg.profile or {}, scrubber)
    from .. import music  # noqa: PLC0415

    soundtrack = music.for_input(m, cfg)  # None unless [music] show = "story"
    if soundtrack:
        extra["soundtrack"] = soundtrack
    from .. import health as healthmod  # noqa: PLC0415

    # a part gets only what happened inside its own window
    hb = healthmod.gold(con, cfg, d, window) if window else m.get("health") if healthmod.settings(cfg)["phone"] else None
    if h := healthmod.for_input(hb):
        extra["health"] = h
    from .. import calendar as calmod  # noqa: PLC0415

    cb = calmod.gold(con, cfg, d, window) if window else m.get("calendar") if calmod.settings(cfg)["on"] else None
    if c := calmod.for_input(cb):
        extra["calendar"] = c
    if soul is not None and soul.avoid_topics:
        # the soul's own "never mention" words are checked like the profile's
        profile["avoid_topics"] = list(dict.fromkeys([*profile.get("avoid_topics", []), *(scrubber.scrub_text(x) for x in soul.avoid_topics)]))
    from .. import boss as bossmod  # noqa: PLC0415

    if bossmod.enabled(cfg) and (bs := bossmod.for_input(bossmod.for_day(con, cfg, d))):
        extra["boss"] = bs
    quiet = screen_sec + ph_sec < QUIET_DAY_SEC
    depth = depth if depth in DEPTHS and not quiet else "standard"  # a quiet day stays short: nothing to go deeper into
    # 0.18 lenses: facts computed here, a rotation so the same angle does not open every episode
    cands = lensmod.compute(con, cfg, d, m, beats, cast, profile, soundtrack, notes_today)
    chosen = lensmod.select(cands, lensmod.recent_lens_ids(con, d), depth, d, quiet)
    if chosen:
        extra["lenses"] = localize(lensmod.for_input(cands, chosen), lang)
    return {
        "story_date": d.isoformat(),
        **({"part": part, "window": window.label(cfg)} if window else {}),
        "episode_no": episode_no,
        "voice": voice,
        "language": lang,
        "depth": depth,
        "quiet_day": quiet,
        "profile": profile,
        "day": localize(day, lang),
        "beats": [
            {k: b[k] for k in ("beat_id", "type", "start", "end", "apps", "titles")}
            | ({"spoken": f"{i18n.spoken_time_id(b['start'])} - {i18n.spoken_time_id(b['end'])}"} if lang == "id" and b.get("start") and b.get("end") else {})
            | {"receipts": localize(b["receipts"], lang), "cast_ids": b["cast_ids"]}
            | ({"photo": shot_hints[b["beat_id"]]} if b["beat_id"] in shot_hints else {})
            | ({"owner_photos": owner_pics[b["beat_id"]]} if b["beat_id"] in owner_pics else {})
            for b in beats
        ],
        "strongest_beat_id": strongest,
        "cast": cast,
        "previous_episodes": prev,
    } | extra | ({"style": st["hash"]} if (st := owner_style(home, cfg, voice, lang)) else {}) | (
        {"register": reg} if (reg := episode_register(cfg, home, voice, lang, st)) else {}
    )


def input_hash(inp: dict, soul=None) -> str:
    """Same input (and, for a custom storyteller, the same soul text) = same episode."""
    blob = json.dumps(inp, sort_keys=True, ensure_ascii=False) + (f"|soul:{soulmod.soul_hash(soul)}" if soul is not None else "")
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def resolve_voice(home: Path, cfg: Config, voice: str | None) -> tuple[str, "soulmod.Soul | None", str]:
    """-> (voice id, the owner's soul or None for a built-in voice, story language)."""
    voice = (voice or default_voice(cfg, home)).lower()
    soul = None
    if voice not in VOICES:
        if not soulmod.exists(home, voice):
            names = ", ".join([*VOICES, *(x["slug"] for x in soulmod.list_all(home) if not x.get("builtin"))])
            raise EpisodeError(f"voice must be one of {names}")
        soul = soulmod.load(home, voice)
        errs = soulmod.validate(soul)
        if errs:
            raise EpisodeError(f"storyteller {voice}: {'; '.join(f'{k}: {v}' for k, v in errs.items())}")
    lang = (soul.language if soul is not None and soul.language else None) or i18n.story_language(cfg)
    return voice, soul, lang


def preview_episode(home: Path, soul_data: dict | None, d: date | None = None, log=print, voice: str | None = None) -> dict:
    """Settings → Storytellers → "Rewrite yesterday with this soul": the newest built
    day (or `d`) written with an unsaved soul. Nothing is stored (only the prompt log);
    the configured provider and the same cloud approval rules apply."""
    paths = Paths(home)
    cfg = Config.load(home)
    soul = None
    if soul_data is not None:
        soul = soulmod.from_dict(soul_data)
        soul.slug = soul.slug or soulmod.slugify(soul.name)
        errs = soulmod.validate(soul)
        if errs:
            return {"ok": False, "errors": errs}
    else:  # "Preview with my style": a built-in voice or a saved soul
        voice, soul, _ = resolve_voice(home, cfg, voice)
    if not paths.db.exists():
        return {"ok": False, "message": i18n.t("cli.soul.err_no_day")}
    con = db.connect(paths.db, read_only=True)
    try:
        if d is None:  # yesterday when it has an episode, else the newest day that has one
            from datetime import timedelta  # noqa: PLC0415

            y = cfg.clock.today() - timedelta(days=1)
            row = con.execute("SELECT story_date FROM gold_episodes WHERE story_date = ?", [y]).fetchone() or con.execute(
                "SELECT max(story_date) FROM gold_episodes"
            ).fetchone()
            d = row[0] if row else None
        if d is None or not con.execute("SELECT 1 FROM gold_daily_metrics WHERE story_date = ?", [d]).fetchone():
            return {"ok": False, "message": i18n.t("cli.soul.err_no_day")}
        lang = (soul.language if soul is not None else "") or i18n.story_language(cfg)
        vid = soul.slug if soul is not None else voice
        no = con.execute("SELECT episode_no FROM gold_episodes WHERE story_date = ? AND mode = 'story' ORDER BY part LIMIT 1", [d]).fetchone()
        inp = build_input(con, cfg, d, vid, no[0] if no else episode_number(con, d), home, lang, soul)
        metrics = json.loads(con.execute("SELECT metrics_json FROM gold_daily_metrics WHERE story_date = ?", [d]).fetchone()[0])
        beats = load_beats(con, d)
    finally:
        con.close()
    outcome, s, pv = narrate(paths, cfg, d, inp, False, log, soul)
    ep = tidy(outcome.episode, inp)
    doc = build_document(ep, outcome, inp, metrics, s, pv, input_hash(inp, soul), soul)
    doc["key_facts"] = key_facts(inp["day"], beats)
    doc["preview"] = True
    doc["markdown_path"] = ""
    return {"ok": True, "date": d.isoformat(), "episode": doc}


# --------------------------------------------------------- generation ------


@dataclass
class Outcome:
    episode: dict
    status: str  # passed | retried | template
    notes: list[str]
    fallback_reason: str | None
    attempts: int


DEPTH_GUIDE = {
    "standard": (
        "Length: a read of about 6 minutes (roughly 1,400-1,800 words). Tell every beat that has something to say in 2-3 paragraphs "
        "(a thin beat may get one), then every lens in INPUT.lenses in 1-2 paragraphs, then the question."
    ),
    "deep": (
        "Length: this is the deeper cut, a read of about 10 minutes (roughly 2,400-3,000 words). Give each beat 3-4 paragraphs: "
        "the scene, what the receipts say, what it did to the rest of the day, and a callback to earlier episodes or the person's own words. "
        "Each lens in INPUT.lenses gets 2-3 paragraphs, a `guess`, and receipts. Depth comes from more of the true material, never from padding."
    ),
}


def user_message(inp: dict) -> str:
    lang = i18n.get("meta.english_name", inp.get("language") or "en")
    guide = "" if inp.get("quiet_day") else DEPTH_GUIDE.get(inp.get("depth") or "standard", "") + "\n\n"
    if inp.get("poster_genre"):
        guide += (
            f"Poster: today's episode is a {inp['poster_genre'].replace('_', ' ')} movie. Also write `tagline`: one line (at most 12 words) "
            "for its poster, in that genre, in the story's language. No numbers, times or app names in it.\n\n"
        )
    return f"Write today's episode in {lang}. Answer with the JSON object only.\n\n{guide}INPUT:\n" + json.dumps(inp, ensure_ascii=False, indent=1)


def retry_message(errs: list[str]) -> str:
    lines = "\n".join(f"- {e}" for e in errs[:25])
    return (
        "The checker rejected that episode:\n"
        f"{lines}\n\n"
        "Rewrite the WHOLE episode as one JSON object with the same keys, fixing every problem. Use only times, durations and counts "
        "that appear in INPUT, copied exactly. When unsure, drop the number and use words."
    )


def evaluate(text: str, inp: dict, instructions: str = "") -> tuple[dict | None, list[str]]:
    try:
        ep = parse_json_text(text)
    except ValueError as e:
        return None, [f"not valid JSON: {e}"]
    # an empty photo caption means "no caption" (the card shows "<app> at HH:MM"): not worth a paid retry
    for act in ep.get("acts") or [] if isinstance(ep, dict) else []:
        if isinstance(act, dict) and isinstance(act.get("photo_caption"), str) and not act["photo_caption"].strip():
            del act["photo_caption"]
    errs = schema_errors(ep)
    if errs:
        return ep, errs
    ep["episode_no"] = inp["episode_no"]
    return ep, facts.check_episode(ep, inp) + (facts.echo_errors(ep, instructions) if instructions else [])


class PromptLog:
    def __init__(self, paths: Paths, d: date, voice: str):
        self.dir = paths.prompt_logs / d.isoformat()
        self.stamp = datetime.now().strftime("%H%M%S")
        self.voice = voice

    def write(self, name: str, payload: dict) -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        p = self.dir / f"{self.stamp}-{self.voice}-{name}.json"
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        return p


def cloud_approved(paths: Paths, s: LLMSettings) -> bool:
    try:
        data = json.loads(paths.cloud_approval.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return any(a.get("provider") == s.provider and a.get("base_url") == s.base_url for a in data.get("approved", []))


def record_approval(paths: Paths, s: LLMSettings, payload_path: Path) -> None:
    try:
        data = json.loads(paths.cloud_approval.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {"approved": []}
    data["approved"] = [a for a in data.get("approved", []) if not (a.get("provider") == s.provider and a.get("base_url") == s.base_url)]
    data["approved"].append(
        {"provider": s.provider, "base_url": s.base_url, "model": s.model, "approved_at": now_utc().isoformat() + "Z", "payload_seen": str(payload_path)}
    )
    paths.home.mkdir(parents=True, exist_ok=True)
    paths.cloud_approval.write_text(json.dumps(data, indent=1), encoding="utf-8")


def narrate(paths: Paths, cfg: Config, d: date, inp: dict, approve_cloud: bool, log, soul=None) -> tuple[Outcome, LLMSettings | None, str]:
    voice = inp["voice"]
    scrubber = Scrubber(cfg.internal_hostnames)
    st = owner_style(paths.home, cfg, voice, inp.get("language") or "en") if inp.get("style") else None
    system, prompt_version = system_prompt(
        voice, inp.get("language") or "en", soul, scrubber.scrub_text, inp.get("register") or "aku-kamu", st, music=bool(inp.get("soundtrack")), health=bool(inp.get("health")), calendar=bool(inp.get("calendar"))
    )
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user_message(inp)}]
    plog = PromptLog(paths, d, voice)
    schema = load_schema()

    def fallback(reason: str, notes=None, attempts=0, s=None) -> tuple[Outcome, LLMSettings | None, str]:
        log(f"  narrator: template episode ({reason})")
        return Outcome(template_episode(inp), "template", notes or [], reason, attempts), s, prompt_version

    try:
        s = LLMSettings.from_config(cfg.llm)
    except ProviderError as e:
        plog.write("payload", {"provider": None, "messages": messages})
        return fallback(str(e))
    if inp.get("depth") == "deep":
        s.timeout_seconds = max(s.timeout_seconds, DEEP_TIMEOUT)
    provider = make_provider(s)
    if inp.get("depth") == "deep":
        provider.max_tokens = DEEP_MAX_TOKENS
    payload = {
        "provider": s.provider,
        "model": s.model,
        "endpoint": provider.endpoint,
        "leaves_this_pc": s.is_cloud,
        "request": provider.request_body(messages, schema),
    }
    payload_path = plog.write("payload", payload)
    log(f"  narrator: prompt payload logged to {payload_path}")
    if not inp["beats"] and inp["day"].get("screen_min", 0) == 0 and not inp.get("notes_today"):
        return fallback("no screen activity recorded for this day", s=s)
    if s.is_cloud:
        if not s.allow_cloud:
            return fallback(
                f"provider {s.provider} sends the episode data off this PC; set allow_cloud = true in [llm] of pipestory.toml to use it", s=s
            )
        if not cloud_approved(paths, s):
            if not approve_cloud:
                return fallback(
                    f"first cloud run needs your approval: read the exact payload in {payload_path}, then rerun with --approve-cloud", s=s
                )
            record_approval(paths, s, payload_path)
            log(f"  narrator: cloud payload approved for {s.provider} ({s.base_url}); stored in {paths.cloud_approval}")
    notes: list[str] = []
    for attempt in (1, 2):
        try:
            text = provider.complete(messages, schema)
        except ProviderError as e:
            plog.write(f"attempt{attempt}", {"error": str(e)})
            return fallback(f"{s.provider}: {e}", notes, attempt, s)
        except Exception as e:  # noqa: BLE001 - any provider crash falls back
            plog.write(f"attempt{attempt}", {"error": repr(e)})
            return fallback(f"{s.provider} failed: {type(e).__name__}: {e}", notes, attempt, s)
        ep, errs = evaluate(text, inp, system)
        plog.write(f"attempt{attempt}", {"response": text, "violations": errs, "usage": provider.last_usage})
        if not errs:
            return Outcome(ep, "passed" if attempt == 1 else "retried", notes, None, attempt), s, prompt_version
        notes = [f"attempt {attempt}: {e}" for e in errs[:20]]
        log(f"  narrator: attempt {attempt} rejected ({len(errs)} problem(s)): {errs[0]}")
        messages = messages + [{"role": "assistant", "content": text}, {"role": "user", "content": retry_message(errs)}]
    return fallback("the narrator failed fact validation twice", notes, 2, s)


R_GUESS_LEAD = re.compile(r"(?i)^(?:my guess|a guess|i guess|guess|tebakanku|tebakan)\b\s*[,:;\-–—]?\s*")


def tidy(ep: dict, inp: dict) -> dict:
    """Post-validation clean-up that never adds facts: names and roles from the
    cast list, highlights that are not in their paragraphs dropped."""
    names = {c["cast_id"]: c for c in inp["cast"]}
    for c in ep.get("cast", []):
        if c["cast_id"] in names:
            c["name"], c["role"] = names[c["cast_id"]]["name"], names[c["cast_id"]]["role"]
        elif c["cast_id"] == "you":
            you = i18n.t("story.template.you", inp.get("language") or "en")
            c["name"], c["role"] = ("Lo" if inp.get("register") == "gue-lo" else you), "hero"
    for a in ep.get("acts", []):
        body = " ".join(a["paragraphs"])
        a["highlights"] = [h for h in a.get("highlights", []) if h and h in body]
    order = {b["beat_id"]: i for i, b in enumerate(inp["beats"])}
    ep["acts"] = sorted(ep.get("acts", []), key=lambda a: order.get(a["beat_id"], 99))
    lorder = {x["lens_id"]: i for i, x in enumerate(inp.get("lenses") or [])}
    ep["lenses"] = sorted((x for x in ep.get("lenses") or [] if x.get("lens_id") in lorder), key=lambda x: lorder[x["lens_id"]])
    for x in ep["lenses"]:
        g = R_GUESS_LEAD.sub("", (x.get("guess") or "").strip()).strip()  # the app labels it "A guess" already
        if g:
            x["guess"] = g[0].upper() + g[1:]
        else:
            x.pop("guess", None)
    if not ep["lenses"]:
        ep.pop("lenses", None)
    if not ep.get("in_your_words"):
        ep.pop("in_your_words", None)
    nt = ep.get("next_time")
    if isinstance(nt, dict) and "bet" in nt:  # a claim the checker cannot settle is dropped, the prediction stays
        from .. import bets  # noqa: PLC0415

        if bet := bets.valid_bet(nt["bet"], inp.get("day")):
            nt["bet"] = bet
        else:
            nt.pop("bet")
    if not (ep.get("question") or "").strip():
        ep.pop("question", None)
    return ep


# ------------------------------------------------------------ public -------


def default_voice(cfg: Config, home: Path | None = None) -> str:
    v = str((cfg.narrator or {}).get("default_voice") or "roast").lower()
    return v if v in VOICES or soulmod.exists(home, v) else "roast"


def _stats(day: dict, lang: str = "en") -> list[dict]:
    """Headline numbers. `id` and `min` are language-neutral (Looking back sums
    them); `label` and `value` are in the story language."""
    S = lambda k: i18n.t(f"story.stats.{k}", lang)  # noqa: E731
    dur = lambda s: i18n.short_duration(s, lang)  # noqa: E731
    out = [{"id": "screen", "label": S("screen"), "value": dur(day.get("screen_time", "0m")), "min": _mins(day.get("screen_time"))}]
    if day.get("longest_focus"):
        out.append({"id": "focus", "label": S("focus"), "value": dur(day["longest_focus"]), "min": _mins(day["longest_focus"])})
    if day.get("phone_time"):
        out.append({"id": "phone", "label": S("phone"), "value": dur(day["phone_time"]), "min": _mins(day["phone_time"])})
    if day.get("pages_visited"):
        out.append({"id": "pages", "label": S("pages"), "value": i18n.fmt_int(day["pages_visited"], lang)})
    if day.get("after_23_time"):
        out.append({"id": "late", "label": S("late"), "value": dur(day["after_23_time"]), "min": _mins(day["after_23_time"])})
    elif day.get("app_switches"):
        out.append({"id": "switches", "label": S("switches"), "value": i18n.fmt_int(day["app_switches"], lang)})
    return out


def _mins(s) -> int:
    return i18n.parse_minutes(s)


def build_document(ep: dict, outcome: Outcome, inp: dict, metrics: dict, s: LLMSettings | None, prompt_version: str, ihash: str, soul=None) -> dict:
    d = date.fromisoformat(inp["story_date"])
    lang = inp.get("language") or "en"
    wd, dl = date_label(d, lang)
    cast_by = {c["cast_id"]: c for c in inp["cast"]}
    doc = dict(ep)
    doc.update(
        {
            "schema": "pipestory.episode/1",
            "story_date": inp["story_date"],
            "part": inp.get("part", 1),
            "episode_id": parts.episode_id(inp["story_date"], inp.get("part", 1)),
            "weekday": wd,
            "date_label": i18n.t("story.date_label", lang, weekday=wd, date=dl),
            "mode": "story",
            "voice": inp["voice"],
            "language": lang,
            "soul": ({"slug": soul.slug, "name": soul.name, "hash": soulmod.soul_hash(soul), "version": soul.version, "emoji": soul.emoji} if soul is not None else None),
            "quiet_day": inp["quiet_day"],
            "depth": inp.get("depth") or "standard",
            "can_go_deeper": not inp["quiet_day"] and bool(inp.get("beats")),
            "validation_status": outcome.status,
            "validation_notes": outcome.notes,
            "fallback_reason": outcome.fallback_reason,
            "provider": s.provider if s else None,
            "model": (s.model if s else None) if outcome.status != "template" else "template",
            "prompt_version": prompt_version,
            "input_hash": ihash,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "stats": _stats(inp["day"], lang),
            "top_apps": [a | {"time": i18n.short_duration(a["time"], lang)} for a in inp["day"].get("top_apps", [])],
            "phone_top_apps": [a | {"time": i18n.short_duration(a["time"], lang)} for a in inp["day"].get("phone_top_apps", [])],
            "phone_strip": metrics.get("phone_strip", []),
            "beats": [{"beat_id": b["beat_id"], "type": b["type"], "start": b["start"], "end": b["end"]} for b in inp["beats"]],
            "cast_details": {
                cid: {k: cast_by[cid].get(k) for k in ("kind", "appearances", "first_seen", "episodes_in_this_role", "today")}
                for cid in (c["cast_id"] for c in doc.get("cast", []))
                if cid in cast_by
            },
            "strip": metrics.get("strip", []),
            "key_facts": [],
            "coverage_pct": (metrics.get("coverage") or {}).get("coverage_pct"),
            "commentary": [{k: n.get(k) for k in ("time", "kind", "text", "mood")} for n in inp.get("notes_today", [])],
            "secrets_sent": 0,
        }
    )
    if inp.get("boss"):  # the weekly boss fight: facts with receipts, shown in the side panel
        doc["boss"] = {k: v for k, v in inp["boss"].items() if k != "note"}
    return doc


def _atomic_write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)


def write_outputs(con, paths: Paths, cfg: Config, doc: dict) -> None:
    d = date.fromisoformat(doc["story_date"])
    part = int(doc.get("part") or 1)
    eid = parts.episode_id(d, part)
    doc["part"], doc["episode_id"] = part, eid
    stories = paths.stories(cfg)
    md_path = stories / render.markdown_name(d, doc["episode_no"])
    doc["markdown_path"] = str(md_path)
    md = render.markdown(doc)
    stories.mkdir(parents=True, exist_ok=True)
    prev = con.execute("SELECT markdown_path FROM gold_episodes WHERE story_date = ? AND mode = 'story' AND part = ?", [d, part]).fetchone()
    if prev and prev[0] and Path(prev[0]) != md_path:
        Path(prev[0]).unlink(missing_ok=True)
    _atomic_write(md_path, md)
    js = json.dumps(doc, ensure_ascii=False, indent=1)
    _atomic_write(paths.episodes / f"{eid}.json", js)
    _atomic_write(paths.episodes / "voices" / f"{eid}.{doc['voice']}.json", js)
    w = doc.get("window_utc") or {}
    con.execute("BEGIN")
    con.execute("DELETE FROM gold_episodes WHERE story_date = ? AND mode = 'story' AND part = ?", [d, part])
    con.execute(
        "INSERT INTO gold_episodes (story_date, mode, episode_no, title, voice, episode_json, episode_markdown, validation_status, validation_notes, "
        "provider, model, prompt_version, input_hash, markdown_path, user_rating, starred, generated_at, part, window_start_utc, window_end_utc, genre) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            d,
            "story",
            doc["episode_no"],
            doc["title"],
            doc["voice"],
            js,
            md,
            doc["validation_status"],
            json.dumps(doc["validation_notes"]),
            doc["provider"],
            doc["model"],
            doc["prompt_version"],
            doc["input_hash"],
            str(md_path),
            None,
            False,
            now_utc(),
            part,
            parse_utc(w["start"]) if w.get("start") else None,
            parse_utc(w["end"]) if w.get("end") else None,
            (doc.get("poster") or {}).get("genre"),
        ],
    )
    con.execute("COMMIT")


def renumber(con, paths: Paths, cfg: Config, log) -> int:
    """Keep episode_no = rank of (story_date, part) after a backfill; rewrites the
    files of any episode whose number changed."""
    rows = con.execute("SELECT story_date, part, episode_no, episode_json FROM gold_episodes WHERE mode = 'story' ORDER BY story_date, part").fetchall()
    changed = 0
    for i, (d, part, no, ej) in enumerate(rows, 1):
        if no == i:
            continue
        if part == 1:
            con.execute("UPDATE gold_episodes SET episode_no = ? WHERE story_date = ? AND mode <> 'story'", [i, d])  # M7 modes follow
        doc = json.loads(ej)
        doc["episode_no"] = i
        write_outputs(con, paths, cfg, doc)
        changed += 1
        log(f"  renumbered {d} part {part}: episode {no} -> {i}")
    return changed


def index_extras(e: dict) -> dict:
    """0.9 feed: what an episode row shows without opening the episode (the screen
    time, a thumbnail and the cast). Small on purpose: no icons (data URLs), no text
    beyond the caption; the phone receives the same index."""
    stats = e.get("stats") or []
    screen = next((s for s in stats if s.get("id") == "screen"), stats[0] if stats else None)
    photos = e.get("photos") or []
    best = next((p for p in photos if p.get("kind") == "shot" and p.get("image")), photos[0] if photos else None)
    photo = None
    if best:
        photo = {k: best.get(k) for k in ("kind", "source", "big", "caption", "app", "image", "beat_id") if best.get(k) is not None}
        photo["lines"] = [{"label": ln.get("label", "")} for ln in (best.get("lines") or [])[:4]]
    cast = [{"cast_id": c.get("cast_id"), "name": c.get("name"), "role": c.get("role")} for c in e.get("cast") or [] if c.get("role") != "hero"]
    return {
        "quiet_day": bool(e.get("quiet_day")),
        "screen": screen.get("value") if screen else None,
        "screen_min": screen.get("min") if screen else None,
        "photo": photo,
        "poster": e.get("poster"),
        "cast": cast,
        "acts": len(e.get("acts") or []),
        **({"boss": b} if (b := _boss_index(e)) else {}),
    }


def _boss_index(e: dict) -> dict | None:
    b = e.get("boss")
    if not b:
        return None
    return {"name": b["boss"]["name"], "hp": b["hp"], "result": b.get("result"), "week_end": b.get("week_end")}


def write_index(con, paths: Paths) -> Path:
    from .. import poster as postermod  # noqa: PLC0415

    postermod.backfill(con, paths, Config.load(paths.home))  # episodes from before 0.25 get a genre
    rows = con.execute(
        "SELECT story_date, episode_no, title, voice, validation_status, markdown_path, episode_json, part, window_start_utc, window_end_utc "
        "FROM gold_episodes WHERE mode = 'story' ORDER BY story_date DESC, part DESC"
    ).fetchall()
    per_day: dict = {}
    for r in rows:
        per_day[r[0]] = per_day.get(r[0], 0) + 1
    items = []
    for d, no, title, voice, st, mdp, ej, part, ws, we in rows:
        e = json.loads(ej)
        eid = parts.episode_id(d, part or 1)
        items.append(
            {
                "id": eid,
                "part": part or 1,
                "parts": per_day[d],
                "window": e.get("window_label") if ws else None,
                "story_date": d.isoformat(),
                "episode_no": no,
                "title": title,
                "dek": e.get("dek"),
                "date_label": e.get("date_label"),
                "voice": voice,
                "validation_status": st,
                "markdown_path": mdp,
                "file": f"{eid}.json",
                "language": e.get("language") or "en",
                "soul_name": (e.get("soul") or {}).get("name"),
                **index_extras(e),
            }
        )
    from .. import boss as bossmod  # noqa: PLC0415

    if not bossmod.enabled(Config.load(paths.home)):  # Settings > Boss fight off: the Home card goes
        for it in items:
            it.pop("boss", None)
    p = paths.episodes / "index.json"
    _atomic_write(p, json.dumps({"schema": "pipestory.index/1", "episodes": items}, ensure_ascii=False, indent=1))
    try:  # what the phone shows of the bets; never fails an episode
        from .. import bets  # noqa: PLC0415

        bets.export_view(paths.home, con)
    except Exception:  # noqa: BLE001
        pass
    return p


def _shots(home: Path, cfg: Config, d: date, doc: dict, beats: list[dict], log, prune: bool = True) -> None:
    """M5: a chosen screenshot replaces the card of its beat; after a finished
    day's episode the unchosen candidates are deleted."""
    from .. import photos  # noqa: PLC0415

    try:
        shots = photos.photo_entries(home, cfg, d, beats, doc.get("acts", []), doc.get("language") or "en")
        doc["photos"] = photos.merge_into(doc.get("photos", []), shots)
        # a part that stops mid-day must leave the candidates of the later parts
        n = photos.prune_unchosen(home, cfg, d, {s["shot_id"] for s in shots.values()}) if prune else 0
        if shots or n:
            log(f"  photos: {len(shots)} screenshot(s) chosen, {n} candidate(s) deleted")
    except Exception as e:  # noqa: BLE001 - a photo problem never stops the episode
        log(f"  screenshots skipped: {type(e).__name__}: {e}")


def _cards(con, cfg: Config, paths: Paths, d: date, log, chrome_dir: Path | None = None, lang: str = "en", window=None) -> list[dict]:
    """Generated snapshot cards (M3); a failure never stops the episode."""
    from .. import snapshots  # noqa: PLC0415

    try:
        return snapshots.build_cards(con, cfg, paths, d, load_beats(con, d, window), chrome_dir, lang)
    except Exception as e:  # noqa: BLE001
        log(f"  snapshot cards skipped: {type(e).__name__}: {e}")
        return []


def _moments(home: Path, d: date) -> list[dict]:
    """The day's moments as already picked (moments.py; the run's `moments` step picks
    them after the episode): a rewritten episode keeps its copy. No storyteller call."""
    from .. import moments  # noqa: PLC0415

    return moments.day(home, d)


@dataclass
class EpisodeResult:
    doc: dict
    action: str  # generated | unchanged | restored
    markdown_path: Path


def build_episode(
    home: Path,
    d: date,
    voice: str | None = None,
    force: bool = False,
    approve_cloud: bool = False,
    log=print,
    toast: bool = True,
    con=None,
    chrome_dir: Path | None = None,
    depth: str = "standard",
    part: int | None = None,
    window: "parts.Window | None" = None,
) -> EpisodeResult:
    """Episode `part` of day d. `part=None`: the day's episode as before 0.17 (the
    whole day, regenerated in place) - or, when the day already has on-demand parts and
    a rest of the day nobody told yet, that rest as the next part. With a `window` the
    part tells only that span (the beats that start inside it)."""
    paths = Paths(home)
    cfg = Config.load(home)
    own = con is None
    con = con or db.connect(paths.db)
    try:
        voice, soul, lang = resolve_voice(home, cfg, voice)
        if part is None:
            existing = parts.part_rows(con, d)
            rest = parts.open_remainder(con, cfg, d) if existing else None
            if rest:
                part, window = parts.next_part(con, d), rest
            else:
                part = existing[-1][0] if existing and existing[-1][1] else 1
                if existing and existing[-1][1]:  # the day's last part, as it was cut
                    window = parts.Window(existing[-1][1], existing[-1][2])
                    day_end = cfg.clock.bounds(d)[1]
                    if window.end < day_end <= datetime.now(timezone.utc).replace(tzinfo=None):
                        # the day is over and what is left is too little to tell: the day is closed
                        con.execute("UPDATE gold_episodes SET window_end_utc = ? WHERE story_date = ? AND mode = 'story' AND part = ?", [day_end, d, part])
                        window = parts.Window(window.start, day_end)
        elif window is None:  # regenerate part N with the window it already has
            row = next((r for r in parts.part_rows(con, d) if r[0] == part), None)
            if row and row[1]:
                window = parts.Window(row[1], row[2])
        if window and window.start == cfg.clock.bounds(d)[0] and window.end >= cfg.clock.bounds(d)[1]:
            window = None  # the whole day is no window
        if part > 1 and window is None:
            raise EpisodeError(f"episode {parts.episode_id(d, part)} has no time window to rebuild")
        eid = parts.episode_id(d, part)
        no = episode_number(con, d, part)
        inp = build_input(con, cfg, d, voice, no, home, lang, soul, depth, part, window)
        ihash = input_hash(inp, soul)
        metrics = json.loads(con.execute("SELECT metrics_json FROM gold_daily_metrics WHERE story_date = ?", [d]).fetchone()[0])
        if window:
            metrics = window_metrics(metrics, load_beats(con, d, window), cfg, d, window)
        from .. import music  # noqa: PLC0415

        soundtrack = music.for_document(metrics, cfg, lang)  # the episode's block, also with show = "list"
        if soundtrack and not inp.get("soundtrack"):
            # the list changes the page, not the story: a new list is a new document
            ihash = hashlib.sha256(f"{ihash}|{json.dumps(soundtrack, sort_keys=True)}".encode()).hexdigest()[:16]
        cur = con.execute("SELECT voice, input_hash, episode_json FROM gold_episodes WHERE story_date = ? AND mode = 'story' AND part = ?", [d, part]).fetchone()
        if not force and cur and cur[0] == voice and cur[1] == ihash:
            doc = json.loads(cur[2])
            if not Path(doc.get("markdown_path", "")).exists() or not (paths.episodes / f"{eid}.json").exists():
                write_outputs(con, paths, cfg, doc)
            write_index(con, paths)
            log(f"episode {no} for {d} ({voice}) is up to date; use --force to regenerate")
            return EpisodeResult(doc, "unchanged", Path(doc["markdown_path"]))
        cache = paths.episodes / "voices" / f"{eid}.{voice}.json"
        if not force and cache.exists():
            try:
                doc = json.loads(cache.read_text(encoding="utf-8"))
            except ValueError:
                doc = None
            if doc and doc.get("input_hash") == ihash:
                if "photos" not in doc:
                    doc["photos"] = _cards(con, cfg, paths, d, log, chrome_dir, lang, window)
                doc["moments"] = _moments(home, d)
                write_outputs(con, paths, cfg, doc)
                write_index(con, paths)
                log(f"episode {no} for {d}: switched to the cached {voice} version")
                return EpisodeResult(doc, "restored", Path(doc["markdown_path"]))
        log(f"writing episode {no} for {d}{f' ({window.label(cfg)})' if window else ''} in the {voice} voice ...")
        from .. import poster as postermod  # noqa: PLC0415

        pfacts = postermod.facts_for(con, cfg, d, metrics, load_beats(con, d, window))
        inp["poster_genre"] = postermod.pick_genre(pfacts)[0]  # after the input hash: a genre alone does not rewrite an episode
        outcome, s, pv = narrate(paths, cfg, d, inp, approve_cloud, log, soul)
        ep = tidy(outcome.episode, inp)
        tagline = ep.pop("tagline", None) if outcome.status != "template" else None
        poster_doc = postermod.make(pfacts, lang, d, tagline)
        doc = build_document(ep, outcome, inp, metrics, s, pv, ihash, soul)
        doc["poster"] = poster_doc
        if window:
            doc["window_utc"] = {"start": fmt_utc(window.start), "end": fmt_utc(window.end)}
            doc["window_label"] = window.label(cfg)
        if soundtrack:
            doc["soundtrack"] = soundtrack
        beats = load_beats(con, d, window)
        doc["key_facts"] = key_facts(inp["day"], beats)
        doc["photos"] = _cards(con, cfg, paths, d, log, chrome_dir, lang, window)
        _shots(home, cfg, d, doc, beats, log, prune=window is None or window.end >= cfg.clock.bounds(d)[1])
        doc["moments"] = _moments(home, d)
        write_outputs(con, paths, cfg, doc)
        renumber(con, paths, cfg, log)
        write_index(con, paths)
        log(f"episode {doc['episode_no']}: \"{doc['title']}\" [{doc['validation_status']}] -> {doc['markdown_path']}")
        if toast:
            from . import notify  # noqa: PLC0415

            notify.episode_toast(cfg, doc, log)
        return EpisodeResult(doc, "generated", Path(doc["markdown_path"]))
    finally:
        if own:
            con.close()
