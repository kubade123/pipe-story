"""Learner mode: topics learned, sources (scrubbed hosts), learning vs doing,
today-I-learned cards, review questions shown the next day, a learning streak
and a skill map.

Review questions are spaced (Leitner boxes): a card made from day D is due on
D+1. "Remembered" moves it up a box (next review after 1, 3, 7, 14, 30 days),
"forgot" sends it back to box 0 (due the next day), "skip" asks again the next
day; after the last box it is retired as learned. Cards and answers live in
`learner/cards.json` in the data folder (the owner's own data, kept and exported)."""

from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

from ..story import fmt_dur
from .common import atomic_json, id_errors, now_iso, read_json, t, text_errors
from .extract import hid

INTERVALS = [1, 3, 7, 14, 30]
MAX_TOPICS = 6
MAX_QUESTIONS = 3
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["cards"],
    "properties": {"cards": {"type": "array", "maxItems": MAX_TOPICS, "items": {
        "type": "object", "additionalProperties": False, "required": ["topic_id", "til", "question", "answer"],
        "properties": {"topic_id": {"type": "string"}, "til": {"type": "string", "minLength": 8, "maxLength": 240},
                       "question": {"type": "string", "minLength": 8, "maxLength": 200}, "answer": {"type": "string", "minLength": 2, "maxLength": 240}}}}},
}


def topics_for_llm(topics: list[dict]) -> list[dict]:
    out = []
    for x in topics[:MAX_TOPICS]:
        item = {"topic_id": x["topic_id"], "topic": x["topic"], "kind": x["kind"], "source": x["source"], "first_seen": x["first"]}
        if x["active_sec"]:
            item["time"] = fmt_dur(x["active_sec"])
        if x["skills"]:
            item["skills"] = x["skills"]
        out.append(item)
    return out


def check(words: dict, inp: dict) -> list[str]:
    ids = {x["topic_id"] for x in inp["topics"]}
    errs = id_errors(words.get("cards", []), "topic_id", ids, "cards") + text_errors(words, inp)
    missing = ids - {c.get("topic_id") for c in words.get("cards", [])}
    if missing:
        errs.append(f"cards: every topic needs a card; missing {sorted(missing)}")
    for i, c in enumerate(words.get("cards", [])):
        if R_BAD_QUESTION.search(c.get("question", "")):
            errs.append(f"cards[{i}].question: ask about the idea itself, not about the note's sentence")
    return errs


GAP_STOP = {"in", "on", "with", "at", "for", "by", "from", "into", "when", "because", "di", "dengan", "untuk", "pada", "dari", "ke", "saat", "karena"}


def cloze(statement: str) -> tuple[str, str] | None:
    """'QUALIFY filters window results in DuckDB' -> ('QUALIFY filters ___ in DuckDB', 'window results'):
    the words after the subject and verb, up to a preposition, become the gap."""
    w = statement.rstrip(".!? ").split()
    if len(w) < 4 or w[0].lower() in {"how", "what", "why", "when", "where", "i", "we", "bagaimana", "kenapa", "mengapa", "apa", "aku", "saya"}:
        return None
    end = next((i for i in range(3, len(w)) if w[i].lower() in GAP_STOP), len(w))
    gap = w[2:end]
    if not 1 <= len(gap) <= 5:
        return None
    return " ".join(w[:2] + ["___"] + w[end:]), " ".join(gap)


def template_card(x: dict, d: date, lang: str) -> dict:
    if x["kind"] == "note":
        stmt = x["topic"].rstrip(". ")
        c = cloze(stmt)
        if c:
            return {"til": t("l.til_note", lang, text=stmt), "question": t("l.q_cloze", lang, cloze=c[0]), "answer": c[1]}
        return {"til": t("l.til_note", lang, text=stmt), "question": t("l.q_note", lang, text=stmt[:120]), "answer": stmt}
    if x["kind"] == "file_type":
        ext = x["topic"].split(" ", 1)[0]
        return {"til": t("l.til_file", lang, ext=ext, file=x["source"]), "question": t("l.q_file", lang, ext=ext, project=x["source"]),
                "answer": x["topic"]}
    til = t("l.til", lang, topic=x["topic"], source=x["source"], time=x["time"]) if x.get("time") else t("l.til_notime", lang, topic=x["topic"], source=x["source"])
    return {"til": til,
            "question": t("l.q", lang, topic=x["topic"]), "answer": t("l.a", lang, source=x["source"], date=d.isoformat())}


def template(topics: list[dict], d: date, lang: str) -> dict:
    return {"cards": [{"topic_id": x["topic_id"]} | template_card(x, d, lang) for x in topics]}


def fake(inp: dict) -> dict:
    """The fake test storyteller: the built-in card, marked as fake in the TIL line."""
    lang = inp.get("language", "en")
    return {"cards": [{"topic_id": x["topic_id"]} | template_card(x, date.fromisoformat(inp["story_date"]), lang)
                      | {"til": f"{x['topic']} (fake storyteller)."} for x in inp["topics"]]}


R_BAD_QUESTION = re.compile(r"[.!]\s+\w+\?$|\b(today i learned|hari ini aku belajar)\b", re.I)


def streak(con, d: date) -> dict:
    days = {r[0] for r in con.execute("SELECT DISTINCT story_date FROM silver_learning_topics WHERE story_date <= ?", [d]).fetchall()}
    n, x = 0, d
    while x in days:
        n += 1
        x -= timedelta(days=1)
    longest, run, prev = 0, 0, None
    for dd in sorted(days):
        run = run + 1 if prev and dd - prev == timedelta(days=1) else 1
        longest = max(longest, run)
        prev = dd
    return {"days": n, "longest": longest, "learning_days_30": sum(1 for dd in days if dd > d - timedelta(days=30))}


# ---------------------------------------------------------------- reviews ---


def store_path(home: Path) -> Path:
    return home / "learner" / "cards.json"


def load_cards(home: Path) -> dict:
    return dict(read_json(store_path(home), {}).get("cards") or {})


def save_cards(home: Path, cards: dict) -> None:
    atomic_json(store_path(home), {"schema": "pipestory.review-cards/1", "cards": cards})


def card_id(d: date, topic_id: str) -> str:
    return "rv-" + hid(d.isoformat(), topic_id)


def add_cards(home: Path, d: date, cards: list[dict]) -> list[str]:
    """Review cards from day D (idempotent: an existing card keeps its progress,
    only its wording is refreshed while it has never been answered)."""
    store = load_cards(home)
    ids = []
    for c in cards[:MAX_QUESTIONS]:
        i = card_id(d, c["topic_id"])
        ids.append(i)
        old = store.get(i)
        if old and old.get("history"):
            continue
        store[i] = {"card_id": i, "from_date": d.isoformat(), "topic_id": c["topic_id"], "topic": c["topic"], "question": c["question"],
                    "answer": c["answer"], "label": card_label(c), "box": 0, "due": (d + timedelta(days=INTERVALS[0])).isoformat(), "retired": False, "history": []}
    save_cards(home, store)
    return ids


def card_label(c: dict) -> str | None:
    """A short heading that does not give the answer away: the topic's first skill
    ("DuckDB"), else the site it was read on; None -> the UI says "your note"."""
    skills = c.get("skills") or []
    if skills:
        return skills[-1] if len(skills) > 1 and skills[0] in ("SQL", "Python") else skills[0]
    if c.get("kind") == "web" and c.get("source"):
        return c["source"]
    return None


def label_of(c: dict) -> str | None:
    """Cards made before labels existed get one from their topic id and text."""
    if "label" in c:
        return c["label"]
    from .extract import skills_for  # noqa: PLC0415

    return card_label({"skills": skills_for(c.get("topic", "")), "kind": c.get("topic_id", "").split(":", 1)[0]})


def due(home: Path, on: date) -> list[dict]:
    """Questions to answer on story day `on`: made on an earlier day and due by then."""
    out = [c for c in load_cards(home).values() if not c["retired"] and c["from_date"] < on.isoformat() and c["due"] <= on.isoformat()
           and not any(h["on"] == on.isoformat() for h in c["history"])]
    return sorted(out, key=lambda c: (c["due"], c["from_date"], c["card_id"]))


def answered_on(home: Path, on: date) -> list[dict]:
    return [c | {"result": next(h["result"] for h in c["history"] if h["on"] == on.isoformat())}
            for c in load_cards(home).values() if any(h["on"] == on.isoformat() for h in c["history"])]


def answer(home: Path, card: str, result: str, on: date) -> dict:
    if result not in ("remembered", "forgot", "skip"):
        raise ValueError("result must be remembered, forgot or skip")
    store = load_cards(home)
    c = store.get(card)
    if not c:
        raise ValueError(f"no review card {card}")
    c["history"] = [h for h in c["history"] if h["on"] != on.isoformat()] + [{"on": on.isoformat(), "result": result, "at": now_iso()}]
    if result == "remembered":
        c["box"] += 1
        if c["box"] >= len(INTERVALS):
            c["retired"] = True
        else:
            c["due"] = (on + timedelta(days=INTERVALS[c["box"]])).isoformat()
    elif result == "forgot":
        c["box"] = 0
        c["due"] = (on + timedelta(days=INTERVALS[0])).isoformat()
    else:
        c["due"] = (on + timedelta(days=1)).isoformat()
    store[card] = c
    save_cards(home, store)
    return c


def overlay(doc: dict, home: Path, d: date) -> dict:
    """Live parts: today's due questions and what was answered on this day."""
    doc["review"] = {"due": [{k: c[k] for k in ("card_id", "from_date", "topic", "question", "answer", "box")} | {"label": label_of(c)} for c in due(home, d)],
                     "answered": [{k: c[k] for k in ("card_id", "from_date", "topic", "question", "result", "box", "due", "retired")} for c in answered_on(home, d)],
                     "tomorrow": [{k: c[k] for k in ("card_id", "topic", "question")} for c in load_cards(home).values() if c["from_date"] == d.isoformat()]}
    return doc
