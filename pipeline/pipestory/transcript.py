"""Word timing for voice-note transcripts: whisper tokens -> words, words -> paragraphs.

Local only (the words live in `<stem>.transcript.json` beside the note). The narrator
never sees them: it keeps using the plain scrubbed text."""

from __future__ import annotations

import re

SENTENCE_END = re.compile(r"[.!?…。]+[\"')\]]*$")
SPECIAL = re.compile(r"^\[_[A-Z]+_(?:\d+)?\]$|^<\|.*\|>$")
# a pause that always starts a new paragraph; shorter pause counts at the end of a sentence
HARD_PAUSE = 2.0
SOFT_PAUSE = 0.8
# never let a paragraph run past this many words without breaking at a sentence end
MAX_WORDS = 70
MIN_WORDS = 6


def words_from_tokens(tokens: list[dict]) -> list[dict]:
    """whisper.cpp `-ojf` tokens ({text, offsets: {from, to} in ms}) -> [{w, start, end}] in seconds.

    A token that starts with a space (or the first token) begins a new word; the rest
    continue it. Special tokens ([_BEG_], [_TT_123]) are dropped. Languages without
    spaces fall back to one word per token, which still seeks well."""
    words: list[dict] = []
    for tk in tokens:
        text = tk.get("text", "")
        if not text.strip() or SPECIAL.match(text.strip()):
            continue
        off = tk.get("offsets") or {}
        try:
            a, b = float(off["from"]) / 1000, float(off["to"]) / 1000
        except (KeyError, TypeError, ValueError):
            continue
        if words and not text[0].isspace():
            words[-1]["w"] += text
            words[-1]["end"] = max(words[-1]["end"], b)
        else:
            words.append({"w": text.strip(), "start": a, "end": max(a, b)})
    return _tidy(words)


def _tidy(words: list[dict]) -> list[dict]:
    """Starts never go backwards and a word never ends after the next one starts."""
    for i, w in enumerate(words):
        if i:
            w["start"] = max(w["start"], words[i - 1]["start"])
        if i + 1 < len(words):
            w["end"] = min(max(w["end"], w["start"]), max(words[i + 1]["start"], w["start"]))
        w["start"], w["end"] = round(w["start"], 2), round(max(w["end"], w["start"]), 2)
    return words


def fake_words(text: str, per_word: float = 0.4) -> list[dict]:
    """Evenly timed words for the `fake` engine (tests, CI without a model)."""
    return [{"w": w, "start": round(i * per_word, 2), "end": round((i + 1) * per_word - 0.05, 2)} for i, w in enumerate(text.split())]


def text_of(words: list[dict]) -> str:
    return " ".join(w["w"] for w in words)


def paragraphs(words: list[dict]) -> list[dict]:
    """Readable paragraphs: [{start, end, first, last}] (word index range, inclusive).

    Break after a sentence end when the speaker paused >= SOFT_PAUSE, after any word
    followed by a pause >= HARD_PAUSE, or at a sentence end once MAX_WORDS is reached.
    A break is held back until the paragraph has MIN_WORDS words, so a stray "Okay."
    does not become its own paragraph."""
    out: list[dict] = []
    first = 0
    for i, w in enumerate(words):
        last = i == len(words) - 1
        gap = 0.0 if last else words[i + 1]["start"] - w["end"]
        n = i - first + 1
        end_of_sentence = bool(SENTENCE_END.search(w["w"]))
        cut = last or (n >= MIN_WORDS and (gap >= HARD_PAUSE or (end_of_sentence and (gap >= SOFT_PAUSE or n >= MAX_WORDS))))
        if cut:
            out.append({"start": words[first]["start"], "end": w["end"], "first": first, "last": i})
            first = i + 1
    return out


def index_at(words: list[dict], t: float) -> int:
    """Index of the word being spoken at time t (the last word that started at or before t); -1 before the first."""
    lo, hi = 0, len(words)
    while lo < hi:
        mid = (lo + hi) // 2
        if words[mid]["start"] <= t:
            lo = mid + 1
        else:
            hi = mid
    return lo - 1


def view(transcript: dict | None) -> dict:
    """What the app needs to show a synced transcript."""
    t = transcript or {}
    words = t.get("words") or []
    return {"words": words, "paragraphs": paragraphs(words) if words else [], "text": t.get("text") or "", "language": t.get("language")}
