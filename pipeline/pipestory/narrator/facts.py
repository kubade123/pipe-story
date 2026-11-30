"""Fact validator (PRD §4 step 6, FR-07).

Every time (HH:MM), duration and count written in an episode must exist in the
narrator input, which is built only from gold metrics, beats, cast, profile
and earlier episodes. Equivalent formats are accepted: 2h 25m = 145 min =
2 hours and 25 minutes; '5 hours' matches anything within 30 minutes of 5 h;
'1,400' = 1400; '96%' matches 96.46.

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
NUMW = rf"(?:(?:{TENS})[- ](?:{ONES})|" + "|".join(sorted(WORDS, key=len, reverse=True)) + ")"
NUM = rf"(?:\d+(?:\.\d+)?|{NUMW})"
H = r"(?:h|hr|hrs|hours?)"
M = r"(?:m|min|mins|minutes?)"
S = r"(?:s|sec|secs|seconds?)"
COUNT_NOUNS = (
    r"tabs?|pages?|sites?|domains?|switch(?:es)?|apps?|times|arcs?|visits?|files?|episodes?|windows?|segments?|"
    r"stretch(?:es)?|sessions?|returns?|projects?|rabbit[- ]holes?|chains?|days?|beats?|acts?"
)

R_TIME = re.compile(r"(?<!\d)(?<!\d:)([01]?\d|2[0-4]):([0-5]\d)(?!\d|:\d)")
R_HM = re.compile(rf"(?<![\w.])({NUM})\s*{H}\.?(?:,?\s*(?:and\s+)?({NUM})\s*{M})?(?![\w])", re.I)
R_MIN = re.compile(rf"(?<![\w.])({NUM})\s*{M}(?![\w])", re.I)
R_SEC = re.compile(rf"(?<![\w.])({NUM})\s*{S}(?![\w])", re.I)
R_PCT = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:%|percent\b)", re.I)
R_WORD_COUNT = re.compile(rf"(?<![\w-])({NUMW})\s+(?:[a-z-]+\s+)?(?:{COUNT_NOUNS})\b", re.I)
R_NUMBER = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(?![\w]|\.\d|,\d{3})")
R_DUR_STR = re.compile(r"^\s*(?:(\d+)h)?\s*(?:(\d+)m)?\s*$")


def _num(s: str) -> float:
    s = s.lower().replace(",", "")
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


def norm_time(h: str, m: str) -> str:
    return f"{int(h) % 24:02d}:{m}"


def allowed_facts(inp: dict) -> Allowed:
    a = Allowed()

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
            for t in R_TIME.finditer(v):
                a.times.add(norm_time(t.group(1), t.group(2)))
            rest = R_TIME.sub(" ", v)
            for found in extract(rest)[1]:
                a.minutes.add(found[0])
            for n in R_NUMBER.finditer(rest):
                x = _num(n.group(1))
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


def extract(text: str):
    """-> (times, durations[(minutes, tolerance, raw)], pcts, counts[(n, raw)]) with
    spans consumed in that order so '2h 25m' is not also read as counts."""
    t = text
    times = []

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

    times = eat(R_TIME, lambda m: norm_time(m.group(1), m.group(2)))

    def hm(m):
        h = _num(m.group(1))
        if m.group(2):
            return (h * 60 + _num(m.group(2)), 1.0, m.group(0).strip())
        tol = 30.0 if h.is_integer() else 6.0
        return (h * 60, tol, m.group(0).strip())

    durs = eat(R_HM, hm)
    durs += eat(R_MIN, lambda m: (_num(m.group(1)), 1.0, m.group(0).strip()))
    durs += eat(R_SEC, lambda m: (_num(m.group(1)) / 60.0, 1.0, m.group(0).strip()))
    pcts = eat(R_PCT, lambda m: (float(m.group(1)), m.group(0).strip()))
    counts = eat(R_WORD_COUNT, lambda m: (int(_num(m.group(1))), m.group(0).strip()))
    for m in R_NUMBER.finditer(t):
        x = _num(m.group(1))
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
    times, durs, pcts, counts = extract(text)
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


def check_episode(ep: dict, inp: dict) -> list[str]:
    """Fact and structure checks beyond the JSON schema."""
    a = allowed_facts(inp)
    errs: list[str] = []
    for path, text in text_fields(ep):
        errs += check_text(path, text, a)
    hook_times = extract(ep.get("hook", ""))[0]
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
