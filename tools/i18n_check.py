#!/usr/bin/env python3
"""Translation check (docs/I18N.md), run in CI. Fails (exit 1) when:

1. a language file lacks a key English has, has a key English does not, or a value
   has another shape (text vs plural vs list, list length);
2. a message's {placeholders} differ from English (every plural form counts);
3. a message is still the English text ("untranslated"), unless its key is listed in
   that file's `meta.same_ok` (names like "Roast", formats like "{n} · {date}");
4. code uses a key that English does not have: t("..."), tl()/S("..."), i18n.t("..."),
   T("...") in Python, tr("...")/t("...") in the tray; for keys built at runtime
   (t(`ui.voices.${v}`)) the fixed prefix must exist;
5. a Svelte template has visible text or an aria-label/title/placeholder/alt that is
   not a translation (hard-coded English), outside a short allowlist (brand names,
   symbols, example values).

    python3 tools/i18n_check.py            # check
    python3 tools/i18n_check.py --stats    # also print key counts per language
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCALES = ROOT / "pipeline" / "pipestory" / "locales"
R_PARAM = re.compile(r"\{(\w+)\}")
PLURAL_FORMS = {"zero", "one", "two", "few", "many", "other"}

# words that are the same in every language (brands, products, protocols)
BRANDS = {
    "PipeStory", "Pipe", "Story", "Chrome", "Windows", "Wi-Fi", "Obsidian", "Markdown", "JSON", "PDF", "Ollama", "Claude",
    "OpenAI", "Gemini", "OpenRouter", "Groq", "Anthropic", "Haiku", "Sonnet", "Opus", "Android", "Roast", "Coach", "Noir",
    "QR", "TCP", "VPN", "API", "LLM", "UTC", "AI", "VS", "Code", "Notepad", "Credential", "Manager", "Episode", "Ep",
}


def flatten(d, prefix=""):
    """{key: value}; plural objects (only plural-form keys) stay one value."""
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict) and not (v and set(v) <= PLURAL_FORMS):
            out.update(flatten(v, key + "."))
        else:
            out[key] = v
    return out


def params_of(v) -> set[str]:
    if isinstance(v, str):
        return set(R_PARAM.findall(v))
    if isinstance(v, dict):
        return set().union(*(params_of(x) for x in v.values()))
    if isinstance(v, list):
        return set().union(*(params_of(x) for x in v)) if v else set()
    return set()


def shape(v) -> str:
    if isinstance(v, dict):
        return "plural"
    if isinstance(v, list):
        return f"list[{len(v)}]"
    return type(v).__name__


def words(text: str) -> list[str]:
    text = R_PARAM.sub(" ", text)
    text = re.sub(r"https?://\S+|\b[\w.-]+\.(?:com|exe|md|json|toml|log|local|ac|id)\b|[\w-]+\\[\w\\.-]+", " ", text)
    return [w for w in re.findall(r"[A-Za-z][A-Za-z'-]{2,}", text) if w not in BRANDS]


def load() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(LOCALES.glob("*.json"))}


def check_catalogs(cats: dict[str, dict]) -> list[str]:
    errs = []
    en = flatten(cats["en"])
    skip = {"meta.code", "meta.name", "meta.english_name", "meta.plural", "meta.bcp47", "meta.same_ok", "narrator.version"}
    for code, cat in cats.items():
        if code == "en":
            continue
        cur = flatten(cat)
        same_ok = set(cat.get("meta", {}).get("same_ok", []))
        for k in sorted(set(en) - set(cur)):
            errs.append(f"{code}: missing key {k}")
        for k in sorted(set(cur) - set(en)):
            errs.append(f"{code}: key {k} is not in en.json")
        for k in sorted(set(en) & set(cur)):
            a, b = en[k], cur[k]
            if k in skip:
                continue
            if shape(a) != shape(b) and not (shape(a) == "plural" and shape(b) == "plural"):
                errs.append(f"{code}: {k} is a {shape(b)}, English has a {shape(a)}")
                continue
            if isinstance(a, dict) and "other" not in b:
                errs.append(f"{code}: {k} has no 'other' plural form")
            if params_of(a) != params_of(b):
                errs.append(f"{code}: {k} placeholders {sorted(params_of(b))} differ from English {sorted(params_of(a))}")
            if k in same_ok:
                continue
            if json.dumps(a, ensure_ascii=False) == json.dumps(b, ensure_ascii=False) and any(
                words(x) for x in (a.values() if isinstance(a, dict) else a if isinstance(a, list) else [a]) if isinstance(x, str)
            ):
                errs.append(f"{code}: {k} is not translated ({str(b)[:60]!r}); translate it or add the key to meta.same_ok")
        for k in sorted(same_ok - set(en)):
            errs.append(f"{code}: meta.same_ok lists unknown key {k}")
    return errs


# ------------------------------------------------------------- code keys --

JS_KEYS = re.compile(r"""(?<![\w.])(?:t|S|T|tl\([^)]*\))\(\s*(["'`])((?:ui|phone|story|cli|toast|tray|souls|meta|narrator)\.[\w.${}-]*)\1""")
PY_KEYS = re.compile(r"""(?:\bi18n\.t|\bi18n\.get|\bt|\bT|\bS)\(\s*f?(["'])((?:ui|phone|story|cli|toast|tray|souls|meta|narrator)\.[\w.{}+ \"'-]*?)\1""")
PY_PREFIX = re.compile(r"""\b([A-Z])\s*=\s*["']((?:story|cli|ui)\.[\w.]+\.)["']""")
RS_KEYS = re.compile(r"""\b(?:tr|t|tr_in)\(\s*(?:&[^,]+,\s*)?"((?:tray|ui|story|toast|cli)\.[\w.]+)\"""")


def key_exists(en: dict, key: str) -> bool:
    flat = flatten(en)
    if "${" in key or "{" in key:
        prefix = re.split(r"\$\{|\{", key)[0]
        return any(k.startswith(prefix) for k in flat)
    return key in flat or any(k.startswith(key + ".") for k in flat)


def check_code(en: dict) -> list[str]:
    errs = []
    files = [*ROOT.glob("app/src/**/*.svelte"), *ROOT.glob("app/src/**/*.ts"), *ROOT.glob("mobile/src/**/*.svelte"), *ROOT.glob("mobile/src/**/*.ts")]
    for p in files:
        if "/test/" in p.as_posix():
            continue
        for m in JS_KEYS.finditer(p.read_text(encoding="utf-8")):
            if not key_exists(en, m.group(2)):
                errs.append(f"{p.relative_to(ROOT)}: unknown key {m.group(2)}")
    for p in (ROOT / "pipeline" / "pipestory").rglob("*.py"):
        text = p.read_text(encoding="utf-8")
        prefixes = dict(PY_PREFIX.findall(text))
        for m in PY_KEYS.finditer(text):
            key = m.group(2)
            if "+" in key or '"' in key or "'" in key:
                continue
            if not key_exists(en, key):
                errs.append(f"{p.relative_to(ROOT)}: unknown key {key}")
        # T(P + "setup_1") style: the constant prefix + the literal
        for var, prefix in prefixes.items():
            for m in re.finditer(rf"""\b\w+\(\s*{var}\s*\+\s*["']([\w.]+)["']""", text):
                if not key_exists(en, prefix + m.group(1)):
                    errs.append(f"{p.relative_to(ROOT)}: unknown key {prefix + m.group(1)}")
    for p in (ROOT / "app" / "src-tauri" / "src").rglob("*.rs"):
        for m in RS_KEYS.finditer(p.read_text(encoding="utf-8")):
            if not key_exists(en, m.group(1)):
                errs.append(f"{p.relative_to(ROOT)}: unknown key {m.group(1)}")
    return errs


# ------------------------------------------------------- hard-coded text --

ALLOWED_TEXT = {"PipeStory", "Pipe", "Story", "P", "★", "☆", "→", "←", "·", "…", "✓", "✗", "!", "▶", "●", "MB", "PC"}
ATTR = re.compile(r"""\b(aria-label|title|placeholder|alt)="([^"{]*)\"""")


def strip_svelte(src: str) -> str:
    src = re.sub(r"<script[\s\S]*?</script>", " ", src)
    src = re.sub(r"<style[\s\S]*?</style>", " ", src)
    src = re.sub(r"<!--[\s\S]*?-->", " ", src)
    # remove {...} expressions (nested braces of one level are enough here)
    prev = None
    while prev != src:
        prev = src
        src = re.sub(r"\{[^{}]*\}", " ", src)
    return src


def check_svelte() -> list[str]:
    errs = []
    for p in [*ROOT.glob("app/src/**/*.svelte"), *ROOT.glob("mobile/src/**/*.svelte")]:
        raw = p.read_text(encoding="utf-8")
        body = strip_svelte(raw)
        for m in ATTR.finditer(body):
            val = m.group(2).strip()
            if val and " " in val and words(val):
                errs.append(f"{p.relative_to(ROOT)}: hard-coded {m.group(1)}=\"{val[:50]}\"")
        text = re.sub(r"<[^>]*>", "\n", body)
        for line in text.splitlines():
            s = line.strip()
            if not s or s in ALLOWED_TEXT:
                continue
            if words(s):
                errs.append(f"{p.relative_to(ROOT)}: hard-coded text {s[:60]!r}")
    return errs


def main() -> int:
    cats = load()
    if "en" not in cats:
        print("en.json is missing", file=sys.stderr)
        return 1
    errs = check_catalogs(cats) + check_code(cats["en"]) + check_svelte()
    if "--stats" in sys.argv:
        for code, cat in cats.items():
            print(f"{code}: {len(flatten(cat))} messages ({cat['meta']['name']})")
    for e in errs:
        print(e)
    print(f"i18n: {len(cats)} languages ({', '.join(cats)}), {len(flatten(cats['en']))} messages, {len(errs)} problem(s)")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
