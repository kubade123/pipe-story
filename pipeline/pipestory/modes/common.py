"""Shared plumbing of the episode modes (M7, PRD §3.4): the storyteller call
with logging, cloud gating, fact check, one retry and template fallback; the
voice of the day; notes; strings in English and Indonesian.

Facts are deterministic (SQL/Python over silver and gold); a mode's LLM only
writes words around them, and those words pass the same fact checker as
episodes (`narrator/facts.py`). Every request is written to
logs/prompts/<date>/ before anything is sent."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from ..config import Config, Paths

PROMPTS = Path(__file__).parent / "prompts"
MODES = ("data", "portfolio", "learner", "balance")
ALL_MODES = ("story",) + MODES
VOICES = ("roast", "coach", "noir")


class ModeError(Exception):
    pass


# ---------------------------------------------------------------- strings --
# One catalog per language (keys are stable). Indonesian is a full translation,
# not a fallback; a missing key falls back to English.

MSG: dict[str, dict[str, str]] = {
    "en": {
        "lang_name": "English",
        "data.typical": "A typical day by your own numbers: nothing far from your usual.",
        "data.no_history": "Your baselines build up after {n} days; for now, today's numbers on their own.",
        "data.high": "{metric} was {value}, well above your usual {usual}.",
        "data.low": "{metric} was {value}, well below your usual {usual}.",
        "data.first": "First time in a while: {metric} at {value}.",
        "data.empty": "Nothing was recorded on this day.",
        "m.screen": "Screen time",
        "m.active": "Active time",
        "m.focus": "Time in focus",
        "m.longest_focus": "Longest focus",
        "m.switches": "App switches",
        "m.pages": "Pages visited",
        "m.sites": "Sites visited",
        "m.rabbit_holes": "Rabbit holes",
        "m.after_23": "After 23:00",
        "m.first": "First activity",
        "m.last": "Last activity",
        "m.phone": "Phone time",
        "m.pickups": "Phone pickups",
        "m.phone_after_23": "Phone after 23:00",
        "m.notes": "Notes",
        "p.project": "Worked on {project}",
        "p.project_sum": "{time} on {project}{files}.",
        "p.files": ", in {files}",
        "p.new_file": "Started {file}",
        "p.new_file_sum": "A new file in {project}: {time} on {file}.",
        "p.new_file_sum_np": "A new file: {time} on {file}.",
        "p.shipped": "Shipped {project}",
        "p.shipped_sum": "Pushed the work on {project} at {time}.",
        "p.note": "In your words",
        "p.rollup_title": "{label}: {n} confirmed",
        "p.bullet": "{title} ({skills})",
        "p.linkedin": "This {period} I {items}. Skills I leaned on: {skills}. #learning #building",
        "p.week": "week",
        "p.month": "month",
        "p.and": "and",
        "l.til": "You read about {topic} on {source} for {time}.",
        "l.til_file": "Your first {ext} file: {file}.",
        "l.til_note": "In your words: {text}",
        "l.q": "What was the key idea of “{topic}”?",
        "l.a": "From {source} on {date}.",
        "l.q_note": "You noted: “{text}”. Can you explain it in your own words?",
        "l.q_file": "What is a {ext} file used for in {project}?",
        "l.none": "No learning recorded today. Doing days count too.",
        "b.long_stretch": "Your longest run without a break was {stretch}. A short walk around the 90-minute mark is a nice reset.",
        "b.late_night": "You were still at it {after_23} after 23:00. Tomorrow could start a little later, if the day allows.",
        "b.few_breaks": "Only {breaks} real break(s) today. Even five minutes away from the screen counts.",
        "b.fragmented": "{fragmented_hours} hour(s) were busy with switching. Closing one or two chats for an hour can buy back focus.",
        "b.phone_late": "The phone kept you company {phone_after_23} after 23:00. Leaving it in another room tonight might help.",
        "b.good": "A balanced day: breaks, focus and an evening off. Keep that rhythm.",
        "b.reflect": "{screen} on screen with {breaks} break(s); {focus_pct}% of the active time was focused.",
        "b.reflect_soft": "A heavy day. {screen} on screen with {breaks} break(s); be gentle with yourself tonight.",
    },
    "id": {
        "lang_name": "Bahasa Indonesia",
        "data.typical": "Hari yang biasa menurut angkamu sendiri: tidak ada yang jauh dari kebiasaanmu.",
        "data.no_history": "Patokanmu terbentuk setelah {n} hari; untuk sekarang, angka hari ini saja.",
        "data.high": "{metric} {value}, jauh di atas biasanya ({usual}).",
        "data.low": "{metric} {value}, jauh di bawah biasanya ({usual}).",
        "data.first": "Pertama kali setelah sekian lama: {metric} {value}.",
        "data.empty": "Tidak ada yang tercatat hari ini.",
        "m.screen": "Waktu layar",
        "m.active": "Waktu aktif",
        "m.focus": "Waktu fokus",
        "m.longest_focus": "Fokus terlama",
        "m.switches": "Pindah aplikasi",
        "m.pages": "Halaman dibuka",
        "m.sites": "Situs dibuka",
        "m.rabbit_holes": "Lubang kelinci",
        "m.after_23": "Setelah 23:00",
        "m.first": "Aktivitas pertama",
        "m.last": "Aktivitas terakhir",
        "m.phone": "Waktu ponsel",
        "m.pickups": "Ponsel diambil",
        "m.phone_after_23": "Ponsel setelah 23:00",
        "m.notes": "Catatan",
        "p.project": "Mengerjakan {project}",
        "p.project_sum": "{time} di {project}{files}.",
        "p.files": ", di {files}",
        "p.new_file": "Memulai {file}",
        "p.new_file_sum": "File baru di {project}: {time} di {file}.",
        "p.new_file_sum_np": "File baru: {time} di {file}.",
        "p.shipped": "Merilis {project}",
        "p.shipped_sum": "Mendorong pekerjaan {project} pukul {time}.",
        "p.note": "Dengan kata-katamu",
        "p.rollup_title": "{label}: {n} dikonfirmasi",
        "p.bullet": "{title} ({skills})",
        "p.linkedin": "{period_cap} ini saya {items}. Keahlian yang saya andalkan: {skills}. #belajar #membangun",
        "p.week": "minggu",
        "p.month": "bulan",
        "p.and": "dan",
        "l.til": "Kamu membaca tentang {topic} di {source} selama {time}.",
        "l.til_file": "File {ext} pertamamu: {file}.",
        "l.til_note": "Dengan kata-katamu: {text}",
        "l.q": "Apa ide utama dari “{topic}”?",
        "l.a": "Dari {source} pada {date}.",
        "l.q_note": "Kamu mencatat: “{text}”. Bisakah kamu menjelaskannya dengan kata-katamu sendiri?",
        "l.q_file": "Untuk apa file {ext} di {project}?",
        "l.none": "Tidak ada yang dipelajari hari ini. Hari mengerjakan juga berarti.",
        "b.long_stretch": "Rentang terlamamu tanpa jeda adalah {stretch}. Jalan sebentar di sekitar menit ke-90 bisa menyegarkan.",
        "b.late_night": "Kamu masih bekerja {after_23} setelah 23:00. Besok boleh mulai sedikit lebih siang, kalau memungkinkan.",
        "b.few_breaks": "Hanya {breaks} jeda sungguhan hari ini. Lima menit jauh dari layar pun berarti.",
        "b.fragmented": "{fragmented_hours} jam penuh dengan pindah-pindah aplikasi. Menutup satu-dua obrolan selama sejam bisa mengembalikan fokus.",
        "b.phone_late": "Ponsel menemanimu {phone_after_23} setelah 23:00. Menaruhnya di ruangan lain malam ini mungkin membantu.",
        "b.good": "Hari yang seimbang: ada jeda, fokus, dan malam yang bebas. Pertahankan iramanya.",
        "b.reflect": "{screen} di layar dengan {breaks} jeda; {focus_pct}% waktu aktif terfokus.",
        "b.reflect_soft": "Hari yang berat. {screen} di layar dengan {breaks} jeda; pelan-pelan saja malam ini.",
    },
}


def t(key: str, lang: str = "en", **kw) -> str:
    s = MSG.get(lang, MSG["en"]).get(key) or MSG["en"][key]
    kw.setdefault("period_cap", str(kw.get("period", "")).capitalize())
    return s.format(**kw)


def language(cfg: Config) -> str:
    """What the stories (and so the modes) are written in: [language] stories,
    else [language] app, else PIPESTORY_LANG, else English."""
    sec = getattr(cfg, "language", None) or {}
    for v in (sec.get("stories"), sec.get("app"), os.environ.get("PIPESTORY_LANG")):
        v = str(v or "").strip().lower()[:2]
        if v in MSG:
            return v
    return "en"


# ------------------------------------------------------------ voice + data --


def voice_of_day(home: Path, cfg: Config, d: date, voice: str | None = None) -> str:
    """The voice the day's story is in (modes follow it), else the default voice."""
    if voice:
        return voice
    try:
        v = json.loads((Paths(home).episodes / f"{d.isoformat()}.json").read_text(encoding="utf-8")).get("voice")
        if v:
            return str(v)
    except (OSError, ValueError):
        pass
    return str((cfg.narrator or {}).get("default_voice") or "roast").lower()


def notes_of_day(con, cfg: Config, d: date) -> tuple[list[dict], bool]:
    """(scrubbed notes of D, soften?) - voice notes feed every mode (M4 rules)."""
    from ..notes import for_input  # noqa: PLC0415

    today, recent = for_input(con, cfg, d)
    moods = [n["mood"] for n in today if n.get("mood")] or [n["mood"] for n in recent[:1] if n.get("mood")]
    return today, bool(moods) and moods[-1] in ("negative", "mixed")


def mode_settings(cfg: Config) -> dict:
    m = dict(cfg.modes or {})
    return {
        "show_balance": bool(m.get("show_balance", True)),
        "learning_domains": [str(x) for x in (m.get("learning_domains") or []) if isinstance(x, str)],
    }


# --------------------------------------------------------------- prompts ---


def _prompt_file(name: str) -> tuple[str, str]:
    raw = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    head, _, body = raw.partition("\n---\n")
    version = head.split(":", 1)[1].strip() if head.startswith("version:") else name
    return body.strip(), version


def tone(voice: str, soften: bool) -> tuple[str, str]:
    """One paragraph of tone for the voice (tones.md: `## roast` sections)."""
    body, ver = _prompt_file("tones")
    parts = dict(re.findall(r"^## (\S+)\n(.*?)(?=^## |\Z)", body, re.S | re.M))
    text = (parts.get(voice) or parts["coach"]).strip()
    if soften and voice == "roast":
        text += "\n" + parts.get("soften", "").strip()
    return text, ver


def system_prompt(mode: str, voice: str, soften: bool, lang: str) -> tuple[str, str]:
    base, bv = _prompt_file("base")
    body, mv = _prompt_file(mode)
    tn, tv = tone(voice, soften)
    lang_line = f"Write every text field in {MSG.get(lang, MSG['en'])['lang_name']}."
    return f"{base}\n\n{body}\n\nTONE ({voice}):\n{tn}\n\n{lang_line}", f"{bv}+{mv}+{tv}"


# ----------------------------------------------------------- validation ----

PREACHY = re.compile(r"\b(you should|you must|you need to|you have to|stop being|never again|kamu harus|anda harus|jangan pernah)\b", re.I)


def text_errors(words: dict, inp: dict) -> list[str]:
    """Every time, duration, count and percentage in the words must be in INPUT."""
    from ..narrator import facts  # noqa: PLC0415

    a = facts.allowed_facts(inp)
    errs: list[str] = []
    for path, text in facts.text_fields(words):
        errs += facts.check_text(path, text, a)
    avoid = [w for w in ((inp.get("profile") or {}).get("avoid_topics") or []) if isinstance(w, str) and w.strip()]
    blob = " ".join(x for _, x in facts.text_fields(words)).lower()
    for w in avoid:
        if re.search(rf"\b{re.escape(w.lower())}\b", blob):
            errs.append(f"mentions an avoided topic: {w!r}")
    return errs


def id_errors(items: list[dict], key: str, allowed: set[str], where: str, unique: bool = True) -> list[str]:
    errs, seen = [], set()
    for i, it in enumerate(items):
        v = it.get(key)
        if v not in allowed:
            errs.append(f"{where}[{i}].{key} {v!r} is not one of {sorted(allowed)}")
        elif unique and v in seen:
            errs.append(f"{where}[{i}].{key} {v!r} is used twice")
        seen.add(v)
    return errs


# ------------------------------------------------------------ the LLM ------


@dataclass
class Words:
    words: dict | None
    status: str  # passed | retried | template
    notes: list[str] = field(default_factory=list)
    fallback_reason: str | None = None
    provider: str | None = None
    model: str | None = None
    prompt_version: str = ""
    calls: int = 0


def user_message(mode: str, inp: dict) -> str:
    return f"Write the {mode} page of this day. Answer with the JSON object only.\n\nINPUT:\n" + json.dumps(inp, ensure_ascii=False, indent=1)


def retry_message(errs: list[str]) -> str:
    lines = "\n".join(f"- {e}" for e in errs[:25])
    return (
        f"The checker rejected that answer:\n{lines}\n\nRewrite the WHOLE answer as one JSON object with the same keys, fixing every problem. "
        "Use only times, durations, counts and percentages that appear in INPUT, copied exactly, and only the ids given. When unsure, use words instead of numbers."
    )


def write_words(paths: Paths, cfg: Config, d: date, mode: str, inp: dict, schema: dict, check, log=print) -> Words:
    """Ask the storyteller for a mode's words. Never raises: any problem -> template (words None)."""
    import jsonschema  # noqa: PLC0415

    from ..narrator.engine import cloud_approved  # noqa: PLC0415
    from ..narrator.providers import LLMSettings, ProviderError, make_provider, parse_json_text  # noqa: PLC0415

    system, pv = system_prompt(mode, inp.get("voice", "coach"), bool(inp.get("soften")), inp.get("language", "en"))
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user_message(mode, inp)}]
    logdir = paths.prompt_logs / d.isoformat()
    stamp = datetime.now().strftime("%H%M%S")

    def plog(name: str, payload: dict) -> Path:
        logdir.mkdir(parents=True, exist_ok=True)
        p = logdir / f"{stamp}-mode-{mode}-{name}.json"
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        return p

    def fallback(reason: str, notes=None, calls=0, s=None) -> Words:
        log(f"  {mode}: built-in words ({reason})")
        return Words(None, "template", notes or [], reason, s.provider if s else None, "template", pv, calls)

    try:
        s = LLMSettings.from_config(cfg.llm)
    except ProviderError as e:
        plog("payload", {"provider": None, "messages": messages})
        return fallback(str(e))
    prov = make_provider(s)
    plog("payload", {"provider": s.provider, "model": s.model, "endpoint": prov.endpoint, "leaves_this_pc": s.is_cloud,
                     "request": prov.request_body(messages, schema)})
    if s.provider == "none":
        return fallback("no storyteller is selected", s=s)
    if s.is_cloud and not (s.allow_cloud and cloud_approved(paths, s)):
        return fallback(f"{s.provider} sends data off this PC and is not allowed and approved yet (Settings > Storyteller)", s=s)
    notes: list[str] = []
    for attempt in (1, 2):
        try:
            text = prov.complete(messages, schema)
        except ProviderError as e:
            plog(f"attempt{attempt}", {"error": str(e)})
            return fallback(f"{s.provider}: {e}", notes, attempt, s)
        except Exception as e:  # noqa: BLE001 - any provider crash falls back
            plog(f"attempt{attempt}", {"error": repr(e)})
            return fallback(f"{s.provider} failed: {type(e).__name__}: {e}", notes, attempt, s)
        try:
            words = parse_json_text(text)
            jsonschema.validate(words, schema)
            errs = check(words, inp)
        except ValueError as e:
            words, errs = None, [f"not valid JSON: {e}"]
        except jsonschema.ValidationError as e:
            words, errs = None, [f"schema: {'/'.join(str(p) for p in e.absolute_path) or '(root)'}: {e.message}"[:300]]
        plog(f"attempt{attempt}", {"response": text, "violations": errs, "usage": prov.last_usage})
        if not errs:
            return Words(words, "passed" if attempt == 1 else "retried", notes, None, s.provider, s.model, pv, attempt)
        notes = [f"attempt {attempt}: {e}" for e in errs[:20]]
        log(f"  {mode}: attempt {attempt} rejected ({len(errs)} problem(s)): {errs[0]}")
        messages = messages + [{"role": "assistant", "content": text}, {"role": "user", "content": retry_message(errs)}]
    return fallback("the words failed the fact check twice", notes, 2, s)


# ---------------------------------------------------------------- files ----


def atomic_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def now_iso() -> str:
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
