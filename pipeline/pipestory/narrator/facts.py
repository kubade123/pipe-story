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
from functools import lru_cache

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
# a bare "s" only after a digit: "5s", "5 s" are seconds, "ones" / "tens" are not
S = r"(?:(?<=\d)\s?s|sec|secs|seconds?|detik|dtk)"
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
        # "dua jam setengah" = 2.5 h too (not "jam setengah 3", a clock time)
        half_after = rf"(?:\s+setengah(?!\s+(?:\d|{NUMW_ID})))?"
        self.hm = re.compile(rf"(?<![\w.,])({num}){half}\s*{H}\.?(?:,?\s*(?:and\s+|dan\s+)?({num})\s*{M}|{half_after})(?![\w])", re.I)
        self.se = re.compile(r"(?<![\w-])(setengah\s+jam|sejam(?:\s+setengah)?|semenit|seperempat\s+jam)(?![\w])", re.I)
        # durations said with words and no digit: "an hour", "half an hour", "an hour and a half",
        # "one and a half hours", "a quarter of an hour", "a couple of hours"
        self.en_se = re.compile(
            rf"(?<![\w-])(?:(an?\s+hour(?:\s+and\s+a\s+half)?)|(half\s+an\s+hour|an?\s+half[- ]hour|half[- ]hour)|"
            rf"((?:a\s+)?quarter\s+(?:of\s+)?an\s+hour)|(an?\s+couple\s+(?:of\s+)?hours)|({num})\s+and\s+a\s+half\s+hours?)(?![\w])",
            re.I,
        )
        self.min = re.compile(rf"(?<![\w.,])({num})\s*{M}(an)?(?![\w])", re.I)  # "sepuluh menitan" = about ten
        self.sec = re.compile(rf"(?<![\w.,])({num})\s*{S}(?![\w])", re.I)
        self.pct = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*(?:%|percent\b|persen\b)", re.I)
        self.word_count = re.compile(rf"(?<![\w-])({NUMW})\s+(?:[a-z-]+\s+)?(?:{COUNT_NOUNS})\b", re.I)
        # Indonesian clock phrases ("jam 3 sore", "pukul sembilan pagi", "setengah 3 sore",
        # "jam 10 lewat 15 malam"): approximate times, checked within 30 minutes
        h = rf"(?:\d{{1,2}}|{NUMW_ID})"
        part = r"(pagi|siang|sore|petang|malam|dini\s+hari|subuh)"
        tail = rf"(setengah\s+)?({h})(?:\s+(lewat|kurang)\s+({h}|seperempat)(?:\s+menit)?)?"
        not_dur = r"(?!\s*(?:menit|mnt|m\b|j\b|jam\b|detik))"
        self.word_time = [
            # "jam 3 sore", "pukul setengah sembilan", "jam 10 lewat 15": after jam/pukul, part of day optional
            re.compile(rf"(?<!\d )(?<!\d)\b(?:jam|pukul)\s+{tail}{not_dur}(?:\s+{part})?\b", re.I),
            # "3 sore", "setengah 3 sore": a part of day is required
            re.compile(rf"(?<![\w])(){tail}\s+{part}\b", re.I),
        ] if lang == "id" else []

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


R_ALMOST = re.compile(r"(?<![\w-])(?:hampir|nyaris|almost|nearly)\s+(?:sekitar\s+|about\s+)?$", re.I)
R_OVER = re.compile(r"(?<![\w-])(?:lebih\s+dari|melebihi|di\s+atas|over|more\s+than)\s+(?:sekitar\s+|about\s+)?$", re.I)


def extract(text: str, lang: str = "en"):
    """-> (times, durations[(minutes, tolerance, raw, lean)], pcts, counts[(n, raw)]) with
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
    approx = []
    for rx in pt.word_time:
        approx += eat(rx, clock_phrase)

    def hm(m):
        h = pt.num(m.group(1))
        if re.search(r"setengah\s*(?:jam|j)\b|(?:jam|j)\s+setengah$", m.group(0), re.I):  # "dua setengah jam" / "dua jam setengah" = 2.5 h
            h += 0.5
        if m.group(2):
            return (h * 60 + pt.num(m.group(2)), 1.0, m.group(0).strip())
        tol = 30.0 if float(h).is_integer() else 6.0
        return (h * 60, tol, m.group(0).strip())

    def se(m):
        w = m.group(1).lower()
        if w.startswith("setengah"):
            return (30.0, 6.0, w)
        if w.startswith("seperempat"):
            return (15.0, 3.0, w)
        if w.startswith("sejam"):
            return (90.0, 6.0, w) if "setengah" in w else (60.0, 30.0, w)
        return (1.0, 1.0, w)

    def lean(m):
        """'hampir X' / 'almost X' lean below X, 'lebih dari X' / 'over X' above it."""
        before = text[max(0, m.start() - 20) : m.start()]
        if R_ALMOST.search(before):
            return -1
        return 1 if R_OVER.search(before) else 0

    def with_lean(fn):
        def go(m):
            r = fn(m)
            return None if r is None else (*r, lean(m))

        return go

    def en_se(m):
        raw = m.group(0).strip()
        if m.group(1):
            return (90.0, 6.0, raw) if "half" in m.group(1).lower() else (60.0, 30.0, raw)
        if m.group(2):
            return (30.0, 6.0, raw)
        if m.group(3):
            return (15.0, 3.0, raw)
        if m.group(4):
            return (120.0, 30.0, raw)
        return ((pt.num(m.group(5)) + 0.5) * 60, 6.0, raw)

    durs = eat(pt.en_se, with_lean(en_se))
    durs += eat(pt.hm, with_lean(hm))
    durs += eat(pt.se, with_lean(se))
    durs += eat(pt.min, with_lean(lambda m: (pt.num(m.group(1)), 5.0 if m.group(2) else 1.0, m.group(0).strip())))
    durs += eat(pt.sec, with_lean(lambda m: (pt.num(m.group(1)) / 60.0, 1.0, m.group(0).strip())))
    pcts = eat(pt.pct, lambda m: (pt.num(m.group(1)), m.group(0).strip()))
    counts = eat(pt.word_count, lambda m: (int(_num(m.group(1))), m.group(0).strip()))
    for m in pt.number.finditer(t):
        x = pt.num(m.group(1))
        counts.append((x, m.group(0)))
    return times + [a for a in approx if a], durs, pcts, counts


class ApproxTime(str):
    """A clock phrase like "jam 3 sore": its minute of the day, matched within 30 minutes."""

    def __new__(cls, minutes: list[int], raw: str):
        o = super().__new__(cls, "~" + "/".join(f"{x // 60:02d}:{x % 60:02d}" for x in minutes))
        o.minutes, o.raw = minutes, raw
        return o

    def near(self, times, tol: int) -> bool:
        ns = [int(x[:2]) * 60 + int(x[3:]) for x in times]
        return any(min(abs(m - n), 1440 - abs(m - n)) <= tol for m in self.minutes for n in ns)


def clock_phrase(m) -> "ApproxTime | None":
    g = m.groups()
    half, hour, sign, mins = g[-5], g[-4], g[-3], g[-2]
    part = (g[-1] or "").lower().split()[0] if g[-1] else ""
    try:
        h = int(_num(hour))
        mm = 15 if (mins or "").lower() == "seperempat" else int(_num(mins)) if mins else 0
    except (KeyError, ValueError):
        return None
    if not 0 <= h <= 24 or mm > 59:
        return None
    h12 = h % 12
    if part == "pagi":
        h24 = h12
    elif part == "siang":
        h24 = h if h >= 10 else h + 12
    elif part in ("sore", "petang"):
        h24 = h12 + 12
    elif part == "malam":
        h24 = h12 + 12 if h12 >= 5 else h12  # "jam 1 malam" = 01:00, "jam 12 malam" = 00:00
    elif part:  # dini hari, subuh
        h24 = h12
    else:  # no part of day: "jam 3" is 03:00 or 15:00 ("jam 14" is 14:00)
        h24 = h
    minute = h24 * 60 + (mm if sign != "kurang" else -mm)
    if half:  # "setengah 3" = 2:30
        minute -= 30
    alts = [minute % 1440] + ([(minute + 720) % 1440] if not part and h <= 12 else [])
    return ApproxTime(alts, m.group(0).strip())


# gue/lo register (docs/I18N.md): "gue" is the narrator commenting, "lo" is the person. The
# person's recorded actions must never be told as the narrator's own ("gue buka transform.sql").
R_GUE_ACTS = re.compile(
    r"\bgue\s+(?:(?:masih|lagi|udah|sudah|baru|terus|sempat|sempet|langsung|akhirnya|cuma|juga|tadi|mulai|balik|tetap|tetep)\s+)*"
    r"(?:buka|bukain|ngebuka|membuka|mantengin|ngerjain|ngerjakan|mengerjakan|nulis|ngetik|duduk|pindah|balik ke|ngoding|kerja|bekerja|"
    r"scroll|nge-?scroll|mulai|lanjut|lanjutin|nutup|tutup|klik|ngeklik|bolak-balik|nempel|tenggelam|ngilang|beresin|ngedit|edit|"
    r"jalanin|ngejalanin|fokus|betah|nyelesaiin|nyasar|rapat|meeting|login|commit|push)\b",
    re.I,
)


# one register per episode: the pronouns of the other register are mistakes
R_NOT_GUE_LO = re.compile(r"(?<![\w-])(kamu|aku)(?![\w-])", re.I)
R_NOT_AKU_KAMU = re.compile(r"(?<![\w-])(lo|lu|elo|elu|loe|gue|gua|gw)(?![\w-])", re.I)
R_QUOTED = re.compile(r"[\"“][^\"”]*[\"”]")  # a note quoted word for word keeps its own words


def register_errors(ep: dict, inp: dict) -> list[str]:
    reg = inp.get("register")
    if reg not in ("gue-lo", "aku-kamu"):
        return []
    errs = []
    other = R_NOT_GUE_LO if reg == "gue-lo" else R_NOT_AKU_KAMU
    want = "gue/lo" if reg == "gue-lo" else "aku/kamu"
    for path, text in text_fields(ep):
        bare = R_QUOTED.sub(" ", text)
        for m in other.finditer(bare):
            errs.append(f"{path}: '{m.group(0)}' mixes registers; this episode uses {want} everywhere (every act, Previously, Next time)")
        if reg == "gue-lo":
            errs += [f"{path}: '{m.group(0)}' tells the person's own action as the narrator's; the person is 'lo' (lo buka, lo duduk), 'gue' only comments"
                     for m in R_GUE_ACTS.finditer(bare)]
    return errs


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
                if k in ("beat_id", "cast_id", "role", "episode_no", "lens_id", "source"):
                    continue
                add(f"{path}.{k}" if path else k, x)

    add("", {k: v for k, v in ep.items() if k != "episode_no"})
    return out


def check_text(path: str, text: str, a: Allowed) -> list[str]:
    errs = []
    times, durs, pcts, counts = extract(text, a.lang)
    for tm in times:
        if isinstance(tm, ApproxTime):
            if not tm.near(a.times, 30):
                errs.append(f"{path}: time '{tm.raw}' is not near a time in the data")
        elif tm not in a.times:
            errs.append(f"{path}: time {tm} is not in the data")
    for mins, tol, raw, lean in durs:
        # "almost X" needs a value just below X, "over X" one above it
        if not any(abs(mins - x) <= tol and (lean == 0 or (x < mins if lean < 0 else x > mins)) for x in a.minutes):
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


# 0.15 music: a song named in the text ('"Title" by Artist', 'lagu "Judul"') is a fact
R_SONG_BY = re.compile(r"[\"“]([^\"”]{1,100})[\"”]\s*(?:,\s*)?(?:by|dari|oleh|milik|from|—|–)\s+\S", re.I)
R_SONG_WORD = re.compile(r"(?i)\b(?:song|track|tune|lagu|tembang)\s+[\"“]([^\"”]{1,100})[\"”]")


def _song_norm(s: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", s.casefold()).split())


def music_errors(ep: dict, inp: dict) -> list[str]:
    """Songs are facts: a song the text names must be one of `soundtrack.tracks` (with
    no soundtrack in INPUT, no song may be named)."""
    known = {_song_norm(t.get("title", "")) for t in (inp.get("soundtrack") or {}).get("tracks", [])}
    errs = []
    for path, text in text_fields(ep):
        found = [m.group(1) for m in R_SONG_BY.finditer(text)] + [m.group(1) for m in R_SONG_WORD.finditer(text)]
        for title in dict.fromkeys(found):
            n = _song_norm(title)
            if not n:
                continue
            if not known:
                if R_SONG_WORD.search(text):
                    errs.append(f"{path}: names the song \"{title}\", but INPUT has no soundtrack; do not mention music")
            elif n not in known and not any(n in k or k in n for k in known if len(k) >= 4):
                errs.append(f"{path}: the song \"{title}\" is not in INPUT.soundtrack; name only songs from it, exactly as written")
    return errs


def _plain(s: str) -> str:
    """Words only, lower case: the form in which a quote is compared with the person's text."""
    return " ".join(re.sub(r"[^\w]+", " ", (s or "").casefold()).split())


def owner_words(inp: dict) -> dict[str, list[str]]:
    """What the person said or wrote themselves, by source: note texts and the captions
    of their own pictures. These are the only things a quote may come from."""
    notes = [n.get("text") or "" for n in inp.get("notes_today") or []]
    photos = [p.get("caption") or "" for b in inp.get("beats") or [] for p in b.get("owner_photos") or []]
    return {"note": [x for x in notes if x.strip()], "photo": [x for x in photos if x.strip()]}


MAX_QUOTE_WORDS = 40
MIN_QUOTE_WORDS = 2


def _said(quote: str, pool: list[str]) -> bool:
    """The quote's words appear in one text as whole words (not inside 'part')."""
    q = f" {_plain(quote)} "
    return any(q in f" {_plain(t)} " for t in pool)


@lru_cache(maxsize=1)
def _template_quotes() -> frozenset[str]:
    """Ironic quoted phrases the built-in template itself writes ("for a minute"): not speech."""
    from .. import i18n  # noqa: PLC0415

    out: set[str] = set()

    def walk(v):
        if isinstance(v, str):
            out.update(_plain(m.group(0)[1:-1]) for m in re.finditer(r"\"[^\"]*\"", v))
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    for code in i18n.available():
        walk(i18n._raw(code))
    return frozenset(out)


def quote_errors(ep: dict, inp: dict) -> list[str]:
    """A "quoted" phrase in the story must be the person's own words (a note, a voice
    note transcript or a caption of their own picture) or a window title from the data. Songs are checked by music_errors;
    one-word quotes are scare quotes, not speech."""
    corpus = owner_words(inp)
    # a window title or app name the data holds may also be quoted: it is on the screen, not invented speech
    shown = [t for b in inp.get("beats") or [] for t in [*(b.get("titles") or []), *(b.get("apps") or [])] if isinstance(t, str)]
    shown += [c.get("name") for c in inp.get("cast") or [] if isinstance(c.get("name"), str)]
    from ..calendar import titles as event_titles  # noqa: PLC0415

    shown += event_titles(inp)  # an event's name is on their calendar, like a window title
    # the profile is the person's own settings text (goal, inside jokes): also their words
    prof = inp.get("profile") or {}
    mine = [x for v in prof.values() for x in (v if isinstance(v, list) else [v]) if isinstance(x, str)]
    # an earlier episode's title or next-time line may be quoted back
    before = [str(v) for p in inp.get("previous_episodes") or [] for k in ("title", "dek", "next_time") if (v := p.get(k))]
    pool = corpus["note"] + corpus["photo"] + shown + mine + before
    errs = []
    for path, text in text_fields(ep):
        if re.split(r"[.\[]", path)[0] not in ("hook", "acts", "lenses", "previously_on", "next_time"):
            continue
        songs = {_song_norm(m.group(1)) for rx in (R_SONG_BY, R_SONG_WORD) for m in rx.finditer(text)}
        for m in R_QUOTED.finditer(text):
            inner = m.group(0)[1:-1]
            if len(_plain(inner).split()) < MIN_QUOTE_WORDS or _song_norm(inner) in songs or _plain(inner) in _template_quotes():
                continue
            if not _said(inner, pool):
                errs.append(f"{path}: the quote {m.group(0)} is not word for word in the person's own notes, transcripts or captions; quote only what they wrote or said, or drop the quotation marks")
    return errs


def lens_errors(ep: dict, inp: dict) -> list[str]:
    """0.18 sections after the story: every lens in INPUT.lenses is told once (and no other),
    the question to sit with is there and is a question, and every quote is the person's own
    words, verbatim (a quote the person never said is invented)."""
    errs: list[str] = []
    want = [x["lens_id"] for x in inp.get("lenses") or []]
    seen: set[str] = set()
    for i, x in enumerate(ep.get("lenses") or []):
        lid = x.get("lens_id")
        if lid not in want:
            errs.append(f"lenses[{i}].lens_id {lid!r} is not one of INPUT.lenses: {want}")
        elif lid in seen:
            errs.append(f"lenses[{i}].lens_id {lid!r} is used twice")
        seen.add(lid)
        for j, p in enumerate(x.get("paragraphs") or []):
            if not isinstance(p, str) or len(p.split()) < 5:
                errs.append(f"lenses[{i}].paragraphs[{j}]: too thin to be a paragraph; say something true about the facts or leave it out")
    missing = [lid for lid in want if lid not in seen]
    if missing:
        errs.append(f"lenses: INPUT.lenses has {missing} but the episode does not tell them (one entry per lens, in order)")
    q = (ep.get("question") or "").strip()
    if want and not q:
        errs.append("question: a question to sit with tonight is required")
    elif q and not re.search(r"[?？]", q):
        errs.append("question: must be a question (end with a question mark)")
    corpus = owner_words(inp)
    for i, w in enumerate(ep.get("in_your_words") or []):
        quote = _plain(w.get("quote", ""))
        src = w.get("source")
        if not quote:
            continue
        if len(quote.split()) < MIN_QUOTE_WORDS:
            errs.append(f"in_your_words[{i}].quote {w.get('quote')!r}: quote at least {MIN_QUOTE_WORDS} words, or leave this entry out")
            continue
        if len(quote.split()) > MAX_QUOTE_WORDS:
            errs.append(f"in_your_words[{i}].quote: longer than {MAX_QUOTE_WORDS} words; quote a short phrase")
        pool = corpus.get(src or "", [])
        if not pool:
            errs.append(f"in_your_words[{i}]: INPUT has no {src} words to quote; leave this entry out")
        elif not _said(quote, pool):
            errs.append(f"in_your_words[{i}].quote {w.get('quote')!r} is not word for word in the person's own {src} text; copy it exactly or drop it")
    return errs


def check_episode(ep: dict, inp: dict) -> list[str]:
    """Fact and structure checks beyond the JSON schema."""
    a = allowed_facts(inp)
    errs: list[str] = []
    for path, text in text_fields(ep):
        errs += check_text(path, text, a)
    errs += privacy_errors(ep)
    errs += register_errors(ep, inp)
    errs += music_errors(ep, inp)
    errs += lens_errors(ep, inp)
    errs += quote_errors(ep, inp)
    from .. import calendar, health  # noqa: PLC0415

    errs += health.shared_text_errors(ep, inp) + calendar.shared_text_errors(ep, inp)
    hook_times = extract(ep.get("hook", ""), a.lang)[0]
    # a note recorded that day is a concrete moment too (M4: quiet days told by the person)
    moments = set(a.beat_times) | {norm_time(*n["time"].split(":")) for n in inp.get("notes_today", []) if re.match(r"^\d{1,2}:\d{2}$", n.get("time", ""))}
    # Indonesian: a spoken clock time ("jam tiga sore") within 15 minutes of the moment also opens the hook
    if not any(t in moments or (isinstance(t, ApproxTime) and t.near(moments, 15)) for t in hook_times) and a.beat_times:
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
    lang = inp.get("language") or "en"
    blob_all = " ".join(t for _, t in text_fields(ep)).lower()
    for p in inp.get("previous_episodes") or []:
        if (p.get("language") or "en") == lang:
            continue
        for k in ("title", "dek", "next_time"):
            v = (p.get(k) or "").strip().lower()
            if len(v) >= 12 and v in blob_all:
                errs.append(f"quotes the {k} of episode {p.get('episode_no')}, which is in another language; tell it in your own words")
    avoid = [w for w in (inp.get("profile", {}).get("avoid_topics") or []) if isinstance(w, str) and w.strip()]
    if avoid:
        blob = " ".join(t for _, t in text_fields(ep)).lower()
        for w in avoid:
            if re.search(rf"\b{re.escape(w.lower())}\b", blob):
                errs.append(f"mentions an avoided topic: {w!r}")
    return errs
