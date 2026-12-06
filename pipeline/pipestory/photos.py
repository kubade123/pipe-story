"""Screenshots in the story (M5, PRD §5.3, FR-12).

The collector writes candidates to `media/<date>/shots/shot-*.jpg` + `.json`
(active window only, exclusions applied, OCR hits pixelated, polaroid filter,
dHash). Here:

1. `bronze_screenshots` (delete-insert per story_date) from those files.
2. Best moment per beat: candidates inside the beat's window, blank and
   duplicate shots dropped (dHash Hamming distance <= 8), the rest scored by
   trigger and distinctiveness; at most one per beat and `MAX_PER_DAY` per day.
   Shots the owner removed (`removed.json`) never come back.
3. The narrator gets, per chosen beat, a scrubbed OCR snippet (`photo.ocr`) to
   write a short `photo_caption`; only when the storyteller runs on this PC
   (`[screenshots] ocr_to_storyteller = "local_only"`, default) or the owner chose
   "allowed". The image itself never goes to any model.
4. After a finished day's episode is built, unchosen candidates are deleted;
   chosen shots are kept. "Remove photo" deletes one and falls back to the
   generated card.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from . import i18n
from .config import Config, Paths
from .ingest import StepResult, now_utc
from .scrub import Scrubber
from .timeutil import parse_utc

MAX_PER_DAY = 12  # 0.18: one per chapter, and a day now has up to 10 chapters (was 6)
DUP_BITS = 8
WEIGHT = {"new_title": 3.0, "rabbit_hole": 3.0, "late_night": 2.5, "focus_mid": 2.0, "check_in": 1.0, "manual": 1.5}
SHOT = re.compile(r"^shot-\d{8}T\d{6}Z-[0-9a-f]{8}$")
OCR_SNIPPET = 200


def shots_dir(home: Path, d: date | str) -> Path:
    return home / "media" / str(d) / "shots"


def shot_cfg(cfg: Config) -> dict:
    s = {"enabled": False, "max_per_day": 200, "polaroid_filter": True, "exclude_apps": [], "exclude_title_patterns": [], "ocr_to_storyteller": "local_only",
         "keep_unchosen_days": 0, "keep_chosen_days": 0}
    s.update(getattr(cfg, "screenshots", None) or {})
    return s


def removed(home: Path, d: date | str) -> set[str]:
    try:
        return set(json.loads((shots_dir(home, d) / "removed.json").read_text(encoding="utf-8")).get("removed", []))
    except (OSError, ValueError):
        return set()


def scan(home: Path, d: date | str) -> list[dict]:
    out, gone = [], removed(home, d)
    folder = shots_dir(home, d)
    if not folder.exists():
        return out
    for p in sorted(folder.glob("shot-*.json")):
        stem = p.name[: -len(".json")]
        if not SHOT.match(stem):
            continue
        try:
            s = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(s, dict) or s.get("v") != 1 or s.get("shot_id") in gone:
            continue
        img = folder / str(s.get("image", ""))
        if not s.get("image") or "/" in s["image"] or "\\" in s["image"] or not img.exists():
            continue
        s["stem"], s["path"] = stem, str(img)
        out.append(s)
    return out


def ingest(con, cfg: Config, home: Path, d: date) -> StepResult:
    shots = scan(home, d)
    ts = now_utc()
    rows = [
        (s["shot_id"], s.get("device_id"), parse_utc(s["captured_utc"]), s.get("app_key"), s.get("trigger"), s["path"], s.get("phash"),
         int(s.get("ocr_redactions") or 0), d, ts)
        for s in shots
    ]
    con.execute("BEGIN")
    con.execute("DELETE FROM bronze_screenshots WHERE story_date = ?", [d])
    if rows:
        con.executemany("INSERT INTO bronze_screenshots VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    con.execute("COMMIT")
    st = shot_cfg(cfg)
    return StepResult(len(rows), len(rows), f"{len(rows)} screenshot candidate(s)" + ("" if st["enabled"] or rows else " (screenshots are off)"))


def _hamming(a: str | None, b: str | None) -> int:
    try:
        return bin(int(a or "0", 16) ^ int(b or "0", 16)).count("1")
    except ValueError:
        return 64


def choose(shots: list[dict], beats: list[dict], clock, d: date) -> dict[str, dict]:
    """beat_id -> the chosen shot. Beats are tried strongest first."""
    def local(s):
        t = clock.tz.to_local(parse_utc(s["captured_utc"]))
        return t.strftime("%H:%M"), t

    picked: dict[str, dict] = {}
    used: list[dict] = []
    start_of_day = datetime.combine(d, clock.day_start)
    for b in sorted(beats, key=lambda b: -b.get("strength", 0)):
        if len(picked) >= MAX_PER_DAY:
            break
        # beat window in local datetime (times after midnight belong to the next calendar day)
        def at(hm: str) -> datetime:
            h, m = map(int, hm.split(":"))
            t = datetime.combine(d, datetime.min.time()).replace(hour=h, minute=m)
            return t + timedelta(days=1) if t < start_of_day else t
        lo, hi = at(b["start"]) - timedelta(minutes=2), at(b["end"]) + timedelta(minutes=2)
        cands = [s for s in shots if lo <= local(s)[1] <= hi]
        cands = [s for s in cands if all(_hamming(s.get("phash"), u.get("phash")) > DUP_BITS for u in used)]
        if not cands:
            continue

        def score(s):
            others = [_hamming(s.get("phash"), o.get("phash")) for o in shots if o is not s] or [32]
            return WEIGHT.get(s.get("trigger"), 1.0) + (sum(others) / len(others)) / 64.0 - 0.05 * int(s.get("ocr_redactions") or 0)

        best = max(cands, key=score)
        picked[b["beat_id"]] = best
        used.append(best)
    return picked


def ocr_allowed(cfg: Config) -> bool:
    """May OCR snippets go to the storyteller? Local models yes by default; a cloud
    model only when the owner chose `ocr_to_storyteller = "allowed"`."""
    from .narrator.providers import LLMSettings, ProviderError  # noqa: PLC0415

    mode = str(shot_cfg(cfg).get("ocr_to_storyteller") or "local_only")
    if mode == "never":
        return False
    try:
        s = LLMSettings.from_config(cfg.llm)
    except ProviderError:
        return False
    return mode == "allowed" or not s.is_cloud


def snippet(s: dict, cfg: Config) -> str:
    text = " ".join((s.get("ocr_text") or "").split())
    text = Scrubber(cfg.internal_hostnames).scrub_text(text) or ""
    return text[:OCR_SNIPPET]


def for_input(home: Path, cfg: Config, d: date, beats: list[dict]) -> dict[str, dict]:
    """beat_id -> {"ocr": scrubbed snippet} for the narrator (empty when not allowed)."""
    if not ocr_allowed(cfg):
        return {}
    picked = choose(scan(home, d), beats, cfg.clock, d)
    return {bid: {"ocr": snippet(s, cfg)} for bid, s in picked.items() if snippet(s, cfg)}


def photo_entries(home: Path, cfg: Config, d: date, beats: list[dict], acts: list[dict], lang: str = "en") -> dict[str, dict]:
    """beat_id -> the photo entry of the episode JSON for a chosen screenshot."""
    picked = choose(scan(home, d), beats, cfg.clock, d)
    captions = {a["beat_id"]: a.get("photo_caption") for a in acts}
    out = {}
    from .story import app_name  # noqa: PLC0415

    for bid, s in picked.items():
        t = cfg.clock.tz.to_local(parse_utc(s["captured_utc"])).strftime("%H:%M")
        out[bid] = {
            "beat_id": bid, "kind": "shot", "source": "shot", "time": t, "big": "", "lines": [],
            "caption": (captions.get(bid) or i18n.t("story.cards.shot_caption", lang, app=app_name(s.get("app_key")), time=t))[:60],
            "image": f"shots/{s['image']}", "shot_id": s["shot_id"], "app": s.get("app_key"),
        }
    return out


def prune_unchosen(home: Path, cfg: Config, d: date, chosen_ids: set[str]) -> int:
    """After the episode of a finished day: delete the candidates not chosen."""
    if d >= cfg.clock.today() or int(shot_cfg(cfg).get("keep_unchosen_days") or 0) > 0:
        return 0  # Settings > Storage: keep them N days (storage.sweep_screenshots deletes them later)
    n = 0
    for s in scan(home, d):
        if s["shot_id"] in chosen_ids:
            continue
        folder = shots_dir(home, d)
        (folder / s["image"]).unlink(missing_ok=True)
        (folder / f"{s['stem']}.json").unlink(missing_ok=True)
        n += 1
    return n


def remove(home: Path, d: date, shot_id: str) -> bool:
    """The owner's Remove photo: the file goes, and it is never picked again."""
    hit = [s for s in scan(home, d) if s["shot_id"] == shot_id]
    folder = shots_dir(home, d)
    gone = removed(home, d) | {shot_id}
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "removed.json").write_text(json.dumps({"removed": sorted(gone)}, indent=1), encoding="utf-8")
    for s in hit:
        (folder / s["image"]).unlink(missing_ok=True)
        (folder / f"{s['stem']}.json").unlink(missing_ok=True)
    return bool(hit)


def merge_into(photos: list[dict], shots: dict[str, dict]) -> list[dict]:
    """Episode photos: a chosen screenshot replaces the generated card of its beat."""
    out = [shots.get(p["beat_id"], p) for p in photos]
    have = {p["beat_id"] for p in out}
    out += [s for bid, s in shots.items() if bid not in have]
    return out


def remove_and_patch(home: Path, d: date, shot_id: str) -> dict:
    """Remove photo: delete the screenshot and put the generated card back in the
    stored episode (current voice, cached voices, Markdown); no re-narration."""
    from . import db  # noqa: PLC0415
    from .narrator.engine import _atomic_write, write_index, write_outputs  # noqa: PLC0415

    paths, cfg = Paths(home), Config.load(home)
    found = remove(home, d, shot_id)
    con = db.connect(paths.db)
    try:
        cards = {r[0]: json.loads(r[1]) for r in con.execute(
            "SELECT beat_id, card_json FROM gold_story_photos WHERE story_date = ? AND shot_id IS NULL", [d]).fetchall()}

        def patch(doc: dict) -> bool:
            before = doc.get("photos", [])
            after = [cards.get(p["beat_id"]) if p.get("shot_id") == shot_id else p for p in before]
            doc["photos"] = [p for p in after if p]
            return doc["photos"] != before

        changed = 0
        for (ej,) in con.execute("SELECT episode_json FROM gold_episodes WHERE story_date = ? AND mode = 'story' ORDER BY part", [d]).fetchall():
            doc = json.loads(ej)
            if patch(doc):
                write_outputs(con, paths, cfg, doc)
                write_index(con, paths)
                changed += 1
        for f in [*(paths.episodes / "voices").glob(f"{d.isoformat()}.*.json"), *(paths.episodes / "voices").glob(f"{d.isoformat()}-p*.*.json")]:
            doc = json.loads(f.read_text(encoding="utf-8"))
            if patch(doc):
                _atomic_write(f, json.dumps(doc, ensure_ascii=False, indent=1))
                changed += 1
    finally:
        con.close()
    return {"ok": True, "removed": found, "episodes_updated": changed}
