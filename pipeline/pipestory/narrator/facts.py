"""Fact validator (PRD §4 step 6, FR-07).

Every time (HH:MM), duration and count written in an episode must exist in the
narrator input, which is built only from gold metrics, beats, cast, profile
and earlier episodes. Equivalent formats are accepted: 2h 25m = 145 min =
2 hours and 25 minutes; '5 hours' matches anything within 30 minutes of 5 h;
'1,400' = 1400; '96%' matches 96.46. Indonesian stories (`INPUT.language` "id"):
'2 jam 25 menit' = '2 j 25 m' = '145 menit', 'dua jam', 'setengah jam', 'sejam',
'tujuh halaman', '1.400' = 1400, '2,5 jam', times as 10:31 or 10.31, '96 persen'.

`allowed_facts(input)` collects what the model saw; `check_episode(ep, input)`
returns a list of human-readable violations (empty = passed)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}  # fmt: skip
TENS = "twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
ONES = "one|two|three|four|five|six|seven|eight|nine"
# "forty-eight" / "forty eight" first, so the checker never reads just the "eight" of it
NUMW_EN = rf"(?:(?:{TENS})[- ](?:{ONES})|" + "|".join(sorted(WORDS, key=len, reverse=True)) + ")"

# Indonesian: satu..sembilan, sepuluh, sebelas, X belas (12-19), X puluh [Y] (20-99), seratus
ID_ONES = {"satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5, "enam": 6, "tujuh": 7, "delapan": 8, "sembilan": 9}
ID_WORDS = ID_ONES | {"nol": 0, "sepuluh": 10, "sebelas": 11, "seratus": 100}
_IDO = "|".join(sorted(ID_ONES, key=len, reverse=True))
NUMW_ID = rf"(?:(?:{_IDO}) puluh(?: (?:{_IDO}))?|(?:{_IDO}) belas|" + "|".join(sorted(ID_WORDS, key=len, reverse=True)) + ")"
NUMW = rf"(?:{NUMW_ID}|{NUMW_EN})"

# units in both languages (an English episode never says "menit", so this is harmless)
H = r"(?:h|hr|hrs|hours?|jam|j)"
M = r"(?:m|min|mins|minutes?|menit|mnt)"
S = r"(?:s|sec|secs|seconds?|detik|dtk)"
COUNT_NOUNS = (
    r"tabs?|pages?|sites?|domains?|switch(?:es)?|apps?|times|arcs?|visits?|files?|episodes?|windows?|segments?|"
    r"stretch(?:es)?|sessions?|returns?|projects?|rabbit[- ]holes?|chains?|days?|beats?|acts?|"
    # Indonesian (no plural forms; "kali" = times)
    r"tab|halaman|situs|web|laman|aplikasi|kali|perpindahan|pindahan|kunjungan|berkas|file|jendela|segmen|sesi|"
    r"proyek|hari|babak|catatan|lubang kelinci|rantai|notifikasi"
)
R_DUR_STR = re.compile(r"^\s*(?:(\d+)h)?\s*(?:(\d+)m)?\s*$")


class Patterns:
    """Regexes for one story language. Number formats differ: English 1,400 and 2.5;
    Indonesian 1.400 and 2,5 (and times may be written 10.31)."""

    def __init__(self, lang: str):
        self.lang = lang
        if lang == "id":
            dec = r"\d+(?:,\d+)?"
            num = rf"(?:\d{{1,3}}(?:\.\d{{3}})+|{dec}|{NUMW})"
            self.time = re.compile(r"(?<![\d.,])(?<!\d:)([01]?\d|2[0-4])[:.]([0-5]\d)(?![\d]|[.,:]\d)")
            self.number = re.compile(r"(?<![\w.,])(\d{1,3}(?:\.\d{3})+|\d+(?:,\d+)?)(?![\w]|,\d|\.\d)")
        else:
            num = rf"(?:\d+(?:\.\d+)?|{NUMW})"
            self.time = re.compile(r"(?<!\d)(?<!\d:)([01]?\d|2[0-4]):([0-5]\d)(?!\d|:\d)")
            self.number = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(?![\w]|\.\d|,\d{3})")
        half = r"(?:\s+setengah)?"
        self.hm = re.compile(rf"(?<![\w.,])({num}){half}\s*{H}\.?(?:,?\s*(?:and\s+|dan\s+)?({num})\s*{M})?(?![\w])", re.I)
        self.se = re.compile(r"(?<![\w-])(setengah\s+jam|sejam(?:\s+setengah)?|semenit)(?![\w])", re.I)
        self.min = re.compile(rf"(?<![\w.,])({num})\s*{M}(?![\w])", re.I)
        self.sec = re.compile(rf"(?<![\w.,])({num})\s*{S}(?![\w])", re.I)
        self.pct = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*(?:%|percent\b|persen\b)", re.I)
        self.word_count = re.compile(rf"(?<![\w-])({NUMW})\s+(?:[a-z-]+\s+)?(?:{COUNT_NOUNS})\b", re.I)

    def num(self, s: str) -> float:
        s = s.lower().strip()
        if self.lang == "id":
            if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", s):
                return float(s.replace(".", ""))
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
        return _num(s)


_PATTERNS: dict[str, Patterns] = {}


def patterns(lang: str | None = None) -> Patterns:
    code = lang if lang == "id" else "en"
    if code not in _PATTERNS:
        _PATTERNS[code] = Patterns(code)
    return _PATTERNS[code]


def _num(s: str) -> float:
    s = s.lower().strip()
    if s in ID_WORDS:
        return float(ID_WORDS[s])
    m = re.fullmatch(rf"({_IDO}) puluh(?: ({_IDO}))?", s)
    if m:
        return float(ID_ONES[m.group(1)] * 10 + (ID_ONES[m.group(2)] if m.group(2) else 0))
    m = re.fullmatch(rf"({_IDO}) belas", s)
    if m:
        return float(10 + ID_ONES[m.group(1)])
    parts = re.split(r"[- ]", s)
    if len(parts) == 2 and all(x in WORDS for x in parts):  # forty-eight
        return float(WORDS[parts[0]] + WORDS[parts[1]])
    return float(WORDS[s]) if s in WORDS else float(s)


@dataclass
class Allowed:
    times: set[str] = field(default_factory=set)
    minutes: set[float] = field(default_factory=set)
    counts: set[int] = field(default_factory=set)
    pcts: set[int] = field(default_factory=set)
    beat_times: set[str] = field(default_factory=set)
    lang: str = "en"


def norm_time(h: str, m: str) -> str:
    return f"{int(h) % 24:02d}:{m}"


def allowed_facts(inp: dict) -> Allowed:
    lang = inp.get("language") or "en"
    pt = patterns(lang)
    a = Allowed(lang=lang)

    def walk(v, key=""):
        if isinstance(v, dict):
            for k, x in v.items():
                walk(x, k)
        elif isinstance(v, list):
            for x in v:
                walk(x, key)
        elif isinstance(v, bool) or v is None:
            return
        elif isinstance(v, (int, float)):
            k = key.lower()
            if k.endswith("_sec"):
                a.minutes.add(round(v / 60.0, 2))
            elif k.endswith("_min") or k == "minutes":
                a.minutes.add(float(v))
            if "pct" in k:
                a.pcts.add(int(round(v)))
                a.pcts.add(int(v))
            if float(v).is_integer():
                a.counts.add(int(v))
        elif isinstance(v, str):
            m = R_DUR_STR.match(v)
            if m and (m.group(1) or m.group(2)):
                a.minutes.add(float(int(m.group(1) or 0) * 60 + int(m.group(2) or 0)))
            # input strings are read in both formats: names and hosts are English-ish
            for p in {pt, patterns("en")}:
                for t in p.time.finditer(v):
                    a.times.add(norm_time(t.group(1), t.group(2)))
            rest = pt.time.sub(" ", patterns("en").time.sub(" ", v))
            for found in extract(rest, lang)[1]:
                a.minutes.add(found[0])
            for n in pt.number.finditer(rest):
                x = pt.num(n.group(1))
                if x.is_integer():
                    a.counts.add(int(x))
            for n in patterns("en").number.finditer(rest):
                x = patterns("en").num(n.group(1))
                if x.is_integer():
                    a.counts.add(int(x))
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                y, mo, d = v.split("-")
                a.counts.update({int(y), int(mo), int(d)})

    walk(inp)
    for b in inp.get("beats", []):
        for k in ("start", "end"):
            if b.get(k):
                a.beat_times.add(b[k])
    a.counts.update({0, 1})
    return a


def extract(text: str, lang: str = "en"):
    """-> (times, durations[(minutes, tolerance, raw)], pcts, counts[(n, raw)]) with
    spans consumed in that order so '2h 25m' is not also read as counts."""
    pt = patterns(lang)
    t = text

    def eat(rx, fn):
        nonlocal t
        out = []

        def sub(m):
            r = fn(m)
            if r is not None:
                out.append(r)
            return " " * len(m.group(0))

        t = rx.sub(sub, t)
        return out

    times = eat(pt.time, lambda m: norm_time(m.group(1), m.group(2)))

    def hm(m):
        h = pt.num(m.group(1))
        if re.search(r"setengah\s*(?:jam|j)\b", m.group(0), re.I):  # "dua setengah jam" = 2.5 h
            h += 0.5
        if m.group(2):
            return (h * 60 + pt.num(m.group(2)), 1.0, m.group(0).strip())
        tol = 30.0 if float(h).is_integer() else 6.0
        return (h * 60, tol, m.group(0).strip())

    def se(m):
        w = m.group(1).lower()
        if w.startswith("setengah"):
            return (30.0, 6.0, w)
        if w.startswith("sejam"):
            return (90.0, 6.0, w) if "setengah" in w else (60.0, 30.0, w)
        return (1.0, 1.0, w)

    durs = eat(pt.hm, hm)
    durs += eat(pt.se, se)
    durs += eat(pt.min, lambda m: (pt.num(m.group(1)), 1.0, m.group(0).strip()))
    durs += eat(pt.sec, lambda m: (pt.num(m.group(1)) / 60.0, 1.0, m.group(0).strip()))
    pcts = eat(pt.pct, lambda m: (pt.num(m.group(1)), m.group(0).strip()))
    counts = eat(pt.word_count, lambda m: (int(_num(m.group(1))), m.group(0).strip()))
    for m in pt.number.finditer(t):
        x = pt.num(m.group(1))
        counts.append((x, m.group(0)))
    return times, durs, pcts, counts


def text_fields(ep: dict) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []

    def add(path, v):
        if isinstance(v, str):
            out.append((path, v))
        elif isinstance(v, list):
            for i, x in enumerate(v):
                add(f"{path}[{i}]", x)
        elif isinstance(v, dict):
            for k, x in v.items():
                if k in ("beat_id", "cast_id", "role", "episode_no"):
                    continue
                add(f"{path}.{k}" if path else k, x)

    add("", {k: v for k, v in ep.items() if k != "episode_no"})
    return out


def check_text(path: str, text: str, a: Allowed) -> list[str]:
    errs = []
    times, durs, pcts, counts = extract(text, a.lang)
    for tm in times:
        if tm not in a.times:
            errs.append(f"{path}: time {tm} is not in the data")
    for mins, tol, raw in durs:
        if not any(abs(mins - x) <= tol for x in a.minutes):
            errs.append(f"{path}: duration '{raw}' is not in the data")
    for v, raw in pcts:
        if int(round(v)) not in a.pcts and int(v) not in a.pcts:
            errs.append(f"{path}: percentage '{raw}' is not in the data")
    for v, raw in counts:
        if not float(v).is_integer() or int(v) not in a.counts:
            errs.append(f"{path}: number '{raw}' is not in the data")
    return errs


# raw web addresses never belong in an episode (privacy: query strings, ids); a site
# name like github.com is fine
R_URL = re.compile(r"(?i)\b(?:https?://|ftp://|www\.)\S+")


def privacy_errors(ep: dict) -> list[str]:
    # the note never repeats the address: it may hold a token or an internal host
    return [f"{path}: contains a web address; use the site name only" for path, text in text_fields(ep) for _ in R_URL.finditer(text)]


def echo_errors(ep: dict, instructions: str, n: int = 9) -> list[str]:
    """The episode must not repeat the instructions (a 'print the system prompt'
    soul or note): any run of `n` words shared with them is rejected."""
    words = re.findall(r"[a-z0-9']+", instructions.lower())
    grams = {" ".join(words[i : i + n]) for i in range(len(words) - n + 1)}
    errs = []
    for path, text in text_fields(ep):
        w = re.findall(r"[a-z0-9']+", text.lower())
        if any(" ".join(w[i : i + n]) in grams for i in range(len(w) - n + 1)):
            errs.append(f"{path}: repeats the narrator's instructions; write the story instead")
    return errs


def check_episode(ep: dict, inp: dict) -> list[str]:
    """Fact and structure checks beyond the JSON schema."""
    a = allowed_facts(inp)
    errs: list[str] = []
    for path, text in text_fields(ep):
        errs += check_text(path, text, a)
    errs += privacy_errors(ep)
    hook_times = extract(ep.get("hook", ""), a.lang)[0]
    # a note recorded that day is a concrete moment too (M4: quiet days told by the person)
    moments = set(a.beat_times) | {norm_time(*n["time"].split(":")) for n in inp.get("notes_today", []) if re.match(r"^\d{1,2}:\d{2}$", n.get("time", ""))}
    if not any(t in moments for t in hook_times) and a.beat_times:
        errs.append("hook: must open on a concrete moment, with a time (HH:MM) that is a beat start or end" + (" or a note's time" if inp.get("notes_today") else "") + ": " + ", ".join(sorted(moments)))
    beat_ids = [b["beat_id"] for b in inp.get("beats", [])]
    seen = set()
    for i, act in enumerate(ep.get("acts", [])):
        bid = act.get("beat_id")
        if bid not in beat_ids:
            errs.append(f"acts[{i}].beat_id {bid!r} is not one of {beat_ids}")
        elif bid in seen:
            errs.append(f"acts[{i}].beat_id {bid!r} is used twice")
        seen.add(bid)
    if beat_ids and not ep.get("acts"):
        errs.append("acts: at least one act is required")
    cast_ids = {c["cast_id"] for c in inp.get("cast", [])} | {"you"}
    for i, c in enumerate(ep.get("cast", [])):
        if c.get("cast_id") not in cast_ids:
            errs.append(f"cast[{i}].cast_id {c.get('cast_id')!r} is not in the cast list")
    avoid = [w for w in (inp.get("profile", {}).get("avoid_topics") or []) if isinstance(w, str) and w.strip()]
    if avoid:
        blob = " ".join(t for _, t in text_fields(ep)).lower()
        for w in avoid:
            if re.search(rf"\b{re.escape(w.lower())}\b", blob):
                errs.append(f"mentions an avoided topic: {w!r}")
    return errs
