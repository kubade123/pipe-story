"""Poster episode (0.24): every episode gets a genre and a one-line tagline; the app
draws the movie poster from them (HTML/CSS/SVG, no AI image, no network).

The genre is picked here, deterministically, from the day's facts (`facts_for`), by the
first matching rule of `pick_genre` (documented in docs/NARRATOR.md, "Poster episode").
The tagline is written by the narrator (validated like the rest of the episode); when it
is missing or rejected, `template_tagline` gives one per genre and language. Facts shown
on the poster come from the episode itself (title, date, cast); nothing here adds a number.

    episodes/<id>.json  ->  "poster": {"genre": "action", "tagline": "...", "rule": "breakthrough", "tagline_source": "narrator"|"template"}
    gold_episodes.genre ->  the same genre, for queries
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from datetime import date
from pathlib import Path

GENRES = ("thriller", "comedy", "drama", "action", "mystery", "horror", "slice_of_life", "documentary")

# thresholds of the rules (see docs/NARRATOR.md)
QUIET_MIN = 60  # screen + phone minutes under this: a quiet day
LATE_MIN = 60  # minutes of work after 23:00
LEARNING_PCT = 35  # share of learning time (of learning + doing)
LEARNING_MIN = 90  # or this many minutes of learning
SWITCHES = 200  # app switches in a day = "everything at once"
SPIRALS = 2  # spiral beats
RABBIT_HOLES = 2  # browsing rabbit holes
LONG_FOCUS_MIN = 90  # a long, steady focus
BUSY_MIN = 240  # screen minutes of a full-ish day


def pick_genre(f: dict) -> tuple[str, str]:
    """(genre, rule) for the day's facts, first match wins. `f` keys (all optional, 0 when absent):
    screen_min, phone_min, late_min, switches, rabbit_holes, learning_min, learning_pct,
    longest_focus_min, beats (list of beat types in time order)."""
    g = lambda k: float(f.get(k) or 0)  # noqa: E731
    beats = list(f.get("beats") or [])
    if g("screen_min") + g("phone_min") < QUIET_MIN:
        return "slice_of_life", "quiet_day"
    if g("late_min") >= LATE_MIN:
        return "horror", "late_night"
    if "breakthrough" in beats:
        i = beats.index("breakthrough")
        if any(b in ("spiral", "turn") for b in beats[:i]):
            return "action", "breakthrough_after_struggle"
    if g("learning_pct") >= LEARNING_PCT or g("learning_min") >= LEARNING_MIN:
        return "documentary", "lots_of_learning"
    if g("switches") >= SWITCHES or beats.count("spiral") >= SPIRALS:
        return "comedy", "spirals_and_switching"
    if g("rabbit_holes") >= RABBIT_HOLES:
        return "mystery", "rabbit_holes"
    if "spiral" in beats or ("turn" in beats and "breakthrough" not in beats):
        return "thriller", "struggle_unresolved"
    if g("longest_focus_min") >= LONG_FOCUS_MIN or g("screen_min") >= BUSY_MIN:
        return "drama", "long_focus"
    return "slice_of_life", "ordinary_day"


# ----------------------------------------------------------------- facts ----


def facts_for(con, cfg, d: date, metrics: dict | None = None, beats: list[dict] | None = None) -> dict:
    """The day's numbers the rules read: from gold_daily_metrics, the story beats and the learning topics."""
    if metrics is None:
        row = con.execute("SELECT metrics_json FROM gold_daily_metrics WHERE story_date = ?", [d]).fetchone()
        metrics = json.loads(row[0]) if row else {}
    if beats is None:
        from .story import load_beats  # noqa: PLC0415

        beats = load_beats(con, d)
    t = metrics.get("totals") or {}
    focus = metrics.get("focus") or {}
    la = focus.get("longest_arc") or {}
    ph = metrics.get("phone") or {}
    f = {
        "screen_min": int((t.get("screen_sec") or 0) // 60),
        "phone_min": int((ph.get("phone_sec") or 0) // 60),
        "late_min": int((metrics.get("late_night_sec") or 0) // 60),
        "switches": int(metrics.get("app_switches") or 0),
        "rabbit_holes": int((metrics.get("browsing") or {}).get("rabbit_holes") or 0),
        "longest_focus_min": int((la.get("active_sec") or 0) // 60),
        "beats": [b["type"] for b in sorted(beats, key=lambda b: (b.get("start") or "", b.get("seq") or 0))],
        "learning_min": 0,
        "learning_pct": 0,
    }
    try:
        from .modes.extract import learning_vs_doing  # noqa: PLC0415

        lv = learning_vs_doing(con, cfg, d)
        f["learning_min"], f["learning_pct"] = int(lv["learning_sec"] // 60), int(lv["learning_pct"])
    except Exception:  # noqa: BLE001 - no learning tables yet: the other rules still work
        pass
    return f


# -------------------------------------------------------------- taglines ----

# No numbers, times or names: a template tagline can never fail the fact check.
TAGLINES: dict[str, dict[str, list[str]]] = {
    "en": {
        "thriller": ["One problem. Zero answers. The clock keeps ticking.", "Some days fight back.", "Nobody leaves this tab alive."],
        "comedy": ["Forty tabs. No plan. All the confidence.", "It seemed like a good idea at the time.", "Focus is a strong word."],
        "drama": ["Some days ask for everything you have.", "A long day, a steady hand.", "It was never going to be easy."],
        "action": ["It broke. Then it broke through.", "After the struggle, the payoff.", "The bug never saw it coming."],
        "mystery": ["One link led to another. Nothing was what it seemed.", "Who opened all these tabs?", "The trail goes cold at the next search."],
        "horror": ["It was still open after midnight.", "The cursor kept blinking. Something was watching.", "Nothing good happens after midnight."],
        "slice_of_life": ["A quiet day, a small story.", "Not much happened. That was the point.", "Sometimes a day is just a day."],
        "documentary": ["A day spent learning how things work.", "Curiosity, observed in its natural habitat.", "Today, the tabs taught back."],
    },
    "id": {
        "thriller": ["Satu masalah. Nol jawaban. Jam terus jalan.", "Ada hari yang melawan balik.", "Gak ada yang keluar dari tab ini hidup-hidup."],
        "comedy": ["Banyak tab. Gak ada rencana. Percaya dirinya penuh.", "Waktu itu kayaknya ide bagus.", "Fokus itu kata yang berat."],
        "drama": ["Ada hari yang minta semua yang lo punya.", "Hari yang panjang, tangan yang tenang.", "Dari awal emang gak bakal gampang."],
        "action": ["Rusak dulu. Terus tembus.", "Habis berjuang, baru kebayar.", "Bug-nya gak nyangka bakal ketemu lo."],
        "mystery": ["Satu link nyambung ke link lain. Gak ada yang seperti kelihatannya.", "Siapa yang buka semua tab ini?", "Jejaknya hilang di pencarian berikutnya."],
        "horror": ["Masih kebuka lewat tengah malam.", "Kursornya kedip terus. Ada yang ngawasin.", "Gak ada hal bagus yang terjadi lewat tengah malam."],
        "slice_of_life": ["Hari yang tenang, cerita yang kecil.", "Gak banyak yang kejadian. Memang itu intinya.", "Kadang hari ya cuma hari."],
        "documentary": ["Sehari penuh belajar gimana sesuatu bekerja.", "Rasa penasaran, diamati di habitat aslinya.", "Hari ini, tab-nya yang ngajarin balik."],
    },
}


def template_tagline(genre: str, lang: str, d: date | str) -> str:
    """One tagline per genre and language, varied by day so it does not repeat day after day."""
    lines = (TAGLINES.get(lang) or TAGLINES["en"]).get(genre) or TAGLINES["en"]["slice_of_life"]
    h = int(hashlib.sha256(f"{d}|{genre}".encode()).hexdigest()[:8], 16)
    return lines[h % len(lines)]


def make(genre_facts: dict, lang: str, d: date | str, tagline: str | None = None) -> dict:
    genre, rule = pick_genre(genre_facts)
    tag = (tagline or "").strip()
    return {
        "genre": genre,
        "rule": rule,
        "tagline": tag or template_tagline(genre, lang, d),
        "tagline_source": "narrator" if tag else "template",
    }


# ------------------------------------------------- older episodes, on open ----


def _write_json(p: Path, doc: dict) -> None:
    if p.exists():
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(p)


def ensure(home: Path, eid: str, con=None) -> dict:
    """The poster of episode `eid` (a date, or date-pN); an episode written before 0.24 gets
    one computed now (no LLM; the tagline is the genre's template) and stored with it."""
    from . import db, parts  # noqa: PLC0415
    from .config import Config, Paths  # noqa: PLC0415

    paths = Paths(home)
    own = con is None
    con = con or db.connect(paths.db)
    try:
        d, part = parts.parse_id(eid)
        row = con.execute("SELECT episode_json FROM gold_episodes WHERE story_date = ? AND mode = 'story' AND part = ?", [d, part]).fetchone()
        if not row:
            return {"ok": False, "message": f"no episode {eid}"}
        doc = json.loads(row[0])
        if (doc.get("poster") or {}).get("genre") in GENRES:
            return {"ok": True, "poster": doc["poster"], "created": False}
        cfg = Config.load(home)
        doc["poster"] = make(facts_for(con, cfg, d), doc.get("language") or "en", d)
        js = json.dumps(doc, ensure_ascii=False, indent=1)
        con.execute(
            "UPDATE gold_episodes SET episode_json = ?, genre = ? WHERE story_date = ? AND mode = 'story' AND part = ?",
            [js, doc["poster"]["genre"], d, part],
        )
        _write_json(paths.episodes / f"{eid}.json", doc)
        voice = doc.get("voice")
        if voice:
            _write_json(paths.episodes / "voices" / f"{eid}.{voice}.json", doc)
        from .narrator.engine import write_index  # noqa: PLC0415

        write_index(con, paths)
        return {"ok": True, "poster": doc["poster"], "created": True}
    finally:
        if own:
            con.close()


def backfill(con, paths, cfg) -> int:
    """Episodes written before 0.24 get their genre (and the genre's template tagline): the list
    on Home and the phone then shows their posters too. Cheap, no LLM; a day without data is skipped."""
    rows = con.execute("SELECT story_date, part, episode_json FROM gold_episodes WHERE mode = 'story' AND genre IS NULL").fetchall()
    n = 0
    for d, part, ej in rows:
        doc = json.loads(ej)
        if (doc.get("poster") or {}).get("genre") not in GENRES:
            try:
                doc["poster"] = make(facts_for(con, cfg, d), doc.get("language") or "en", d)
            except Exception:  # noqa: BLE001 - one odd day must not stop the index
                continue
        from . import parts  # noqa: PLC0415

        eid = parts.episode_id(d, part or 1)
        con.execute("UPDATE gold_episodes SET episode_json = ?, genre = ? WHERE story_date = ? AND mode = 'story' AND part = ?",
                    [json.dumps(doc, ensure_ascii=False, indent=1), doc["poster"]["genre"], d, part])
        _write_json(paths.episodes / f"{eid}.json", doc)
        if doc.get("voice"):
            _write_json(paths.episodes / "voices" / f"{eid}.{doc['voice']}.json", doc)
        n += 1
    return n


def save_png(home: Path, eid: str, b64: str) -> dict:
    """"Save poster": the PNG the app drew, into <data folder>/exports/posters/."""
    try:
        raw = base64.b64decode(b64.strip().split(",", 1)[-1], validate=False)
    except (binascii.Error, ValueError) as e:
        return {"ok": False, "message": f"not a PNG: {e}"}
    if not raw.startswith(b"\x89PNG\r\n\x1a\n") or len(raw) > 25_000_000:
        return {"ok": False, "message": "not a PNG"}
    safe = "".join(c for c in eid if c.isalnum() or c in "-_")[:40] or "episode"
    out = Path(home) / "exports" / "posters" / f"poster-{safe}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(raw)
    return {"ok": True, "path": str(out)}
