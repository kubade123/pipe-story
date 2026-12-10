"""Languages (docs/I18N.md).

One translation file per language: `pipestory/locales/<code>.json`. The same files
are read by the desktop app and the phone (TypeScript), the tray (Rust, embedded at
build time) and this pipeline (stories, templates, toasts, CLI messages). Adding a
language = adding one file; `tools/i18n_check.py` (CI) fails on missing keys,
placeholders that do not match English, and untranslated strings.

Messages use `{name}` placeholders. A message can be a plural object
(`{"one": "...", "other": "..."}`) chosen by the `count` parameter with the
language's plural rule (`meta.plural`: "one_other" like English, "other" like
Indonesian, which has no grammatical plural).

Two settings (`[language]` in pipestory.toml):
- `app`: "auto" (the Windows display language) or a code: the app, tray, toasts
  and the messages of this CLI. The app passes it to the CLI as PIPESTORY_LANG.
- `stories`: "same" (as the app) or a code: what the narrator writes in.
"""

from __future__ import annotations

import json
import locale
import os
import re
import sys
from functools import lru_cache
from pathlib import Path

LOCALES = Path(__file__).parent / "locales"
DEFAULT = "en"
R_PARAM = re.compile(r"\{(\w+)\}")


@lru_cache(maxsize=None)
def _raw(code: str) -> dict:
    p = LOCALES / f"{code}.json"
    return json.loads(p.read_text(encoding="utf-8"))


def available() -> list[str]:
    """Language codes with a translation file, English first."""
    codes = sorted(p.stem for p in LOCALES.glob("*.json"))
    return [DEFAULT] + [c for c in codes if c != DEFAULT]


def languages() -> list[dict]:
    return [{"code": c, "name": _raw(c)["meta"]["name"], "english_name": _raw(c)["meta"]["english_name"]} for c in available()]


def normalize(code: str | None) -> str | None:
    """'id-ID', 'in', 'id_ID.UTF-8', 'Indonesian_Indonesia' -> 'id'; unknown -> None."""
    if not code:
        return None
    c = str(code).strip().lower().replace("_", "-")
    if c.startswith("indonesian"):
        c = "id"
    if c.startswith("english"):
        c = "en"
    c = c.split(".")[0].split("-")[0]
    if c == "in":  # Java/Android's old code for Indonesian
        c = "id"
    return c if c in available() else None


def _lookup(code: str, key: str):
    cur = _raw(code)
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def plural_category(code: str, n) -> str:
    rule = (_raw(code).get("meta") or {}).get("plural", "one_other")
    if rule == "other":
        return "other"
    try:
        return "one" if float(n) == 1 else "other"
    except (TypeError, ValueError):
        return "other"


def fill(text: str, params: dict) -> str:
    return R_PARAM.sub(lambda m: str(params[m.group(1)]) if m.group(1) in params else m.group(0), text)


def get(key: str, lang: str | None = None):
    """The raw value (string, list, dict) in `lang`, falling back to English."""
    code = normalize(lang) or ui_lang()
    v = _lookup(code, key)
    return _lookup(DEFAULT, key) if v is None else v


def t(key: str, lang: str | None = None, **params) -> str:
    """Translate `key` into `lang` (default: the app language). Missing keys fall
    back to English, then to the key itself (the CI check keeps that from happening)."""
    code = normalize(lang) or ui_lang()
    v = _lookup(code, key)
    if v is None:
        v = _lookup(DEFAULT, key)
        code = DEFAULT
    if v is None:
        return key
    if isinstance(v, dict):
        v = v.get(plural_category(code, params.get("count", 0))) or v.get("other") or ""
    if not isinstance(v, str):
        return str(v)
    return fill(v, params)


def translator(lang: str | None):
    code = normalize(lang) or DEFAULT
    return lambda key, **params: t(key, code, **params)


# ----------------------------------------------------------- which language ---


def system_language() -> str:
    """The display language of this PC (Windows: the user's locale name), else LANG."""
    if sys.platform == "win32":
        try:
            import ctypes  # noqa: PLC0415

            buf = ctypes.create_unicode_buffer(85)
            if ctypes.windll.kernel32.GetUserDefaultLocaleName(buf, 85):  # type: ignore[attr-defined]
                n = normalize(buf.value)
                if n:
                    return n
        except Exception:  # noqa: BLE001
            pass
    for env in ("LC_ALL", "LC_MESSAGES", "LANG"):
        n = normalize(os.environ.get(env))
        if n:
            return n
    try:
        n = normalize(locale.getlocale()[0])
        if n:
            return n
    except (ValueError, TypeError):
        pass
    return DEFAULT


def _section(cfg) -> dict:
    if cfg is None:
        return {}
    return dict(getattr(cfg, "language", None) or {}) if not isinstance(cfg, dict) else dict(cfg.get("language") or {})


def app_language(cfg=None) -> str:
    """`[language] app`: "auto" -> the PC's language."""
    pref = str(_section(cfg).get("app") or "auto")
    return normalize(pref) or system_language()


def story_language(cfg=None) -> str:
    """`[language] stories`: "same" -> the app language."""
    pref = str(_section(cfg).get("stories") or "same")
    return normalize(pref) or app_language(cfg)


def ui_lang() -> str:
    """The language of messages this process shows: PIPESTORY_LANG (set by the app),
    else the settings file, else the PC's language."""
    n = normalize(os.environ.get("PIPESTORY_LANG"))
    if n:
        return n
    try:
        from .config import Config, data_home  # noqa: PLC0415

        return app_language(Config.load(data_home()))
    except Exception:  # noqa: BLE001 - a broken settings file still gets messages
        return system_language()


# ---------------------------------------------------------------- formats ---


def fmt_dur(sec: int | float, lang: str = DEFAULT, style: str = "short") -> str:
    """Seconds -> a duration in `lang`. English: '4h 40m' (both styles); Indonesian:
    short '4 j 40 m' (UI chips), long '4 jam 40 menit' (story text)."""
    m = int(round(float(sec) / 60.0))
    return fmt_minutes(m, lang, style)


def fmt_minutes(m: int, lang: str = DEFAULT, style: str = "short") -> str:
    h, mm = divmod(int(m), 60)
    f = get(f"meta.duration.{style}", lang) or get("meta.duration.short", lang)
    if h and mm:
        return fill(f["hm"], {"h": h, "m": mm})
    if h:
        return fill(f["h"], {"h": h})
    return fill(f["m"], {"m": mm})


R_DUR_EN = re.compile(r"^\s*(?:(\d+)h)?\s*(?:(\d+)m)?\s*$")


def localize_duration(text: str, lang: str, style: str = "long") -> str:
    """'4h 40m' (how the pipeline stores durations) -> the same value in `lang`."""
    m = R_DUR_EN.match(text or "")
    if not m or not (m.group(1) or m.group(2)) or normalize(lang) in (None, DEFAULT):
        return text
    return fmt_minutes(int(m.group(1) or 0) * 60 + int(m.group(2) or 0), lang, style)


R_MIN_ANY = re.compile(r"^\s*(?:(\d+)\s*(?:h|j|jam|hours?)\b)?\s*(?:(\d+)\s*(?:m|min|menit|minutes?)\b)?\s*$", re.I)


def parse_minutes(text: str | None) -> int:
    """A duration this pipeline wrote, in any language's format -> minutes (0 if none)."""
    m = R_MIN_ANY.match(text or "")
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0) if m and (m.group(1) or m.group(2)) else 0


def short_duration(text: str, lang: str) -> str:
    """Any duration string -> the short form of `lang` ('4 j 40 m')."""
    n = parse_minutes(text)
    return fmt_minutes(n, lang, "short") if n or R_MIN_ANY.match(text or "") and text.strip() else text


def weekday_name(d, lang: str = DEFAULT) -> str:
    return get("meta.weekdays", lang)[d.weekday()]


def month_name(month: int, lang: str = DEFAULT) -> str:
    return get("meta.months", lang)[month - 1]


def date_label(d, lang: str = DEFAULT) -> tuple[str, str]:
    """('Friday', '27 November') in `lang`."""
    return weekday_name(d, lang), fill(get("meta.date_day_month", lang), {"day": d.day, "month": month_name(d.month, lang)})


def fmt_int(n: int, lang: str = DEFAULT) -> str:
    sep = get("meta.number.thousands", lang)
    return f"{int(n):,}".replace(",", sep)


ID_HOURS = ["dua belas", "satu", "dua", "tiga", "empat", "lima", "enam", "tujuh", "delapan", "sembilan", "sepuluh", "sebelas", "dua belas"]


def spoken_time_id(hhmm: str) -> str:
    """'14:38' -> 'jam setengah tiga sore' (rounded to a quarter hour, how people say it;
    the fact checker accepts it within 30 minutes of the real time)."""
    h, m = int(hhmm[:2]), int(hhmm[3:5])
    q = int(round(m / 15.0)) * 15
    if q == 60:
        h, q = (h + 1) % 24, 0
    nxt = (h + 1) % 24
    base = nxt if q in (30, 45) else h  # "setengah tiga" = 2:30, "tiga kurang seperempat" = 2:45

    def part(x):
        if 4 <= x <= 10:
            return "pagi"
        if 11 <= x <= 14:
            return "siang"
        if 15 <= x <= 17:
            return "sore"
        if 18 <= x <= 23 or x == 0:
            return "malam"
        return "dini hari"

    word = ID_HOURS[base % 12] if base % 12 else "dua belas"
    pr = part(base if q in (30, 45) else h)
    if q == 0:
        return f"jam {word} {pr}"
    if q == 15:
        return f"jam {word} lewat seperempat {pr}"
    if q == 30:
        return f"jam setengah {word} {pr}"
    return f"jam {word} kurang seperempat {pr}"
