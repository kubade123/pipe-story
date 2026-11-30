"""Markdown export (FR-13): stories/YYYY-MM-DD-epNN.md with Obsidian frontmatter.
Highlights use Obsidian's ==mark== syntax; receipts are inline code chips."""

from __future__ import annotations

import json
from datetime import date

ROLE_LABEL = {"hero": "The hero", "villain": "The villain", "temptation": "The temptation", "sidekick": "The sidekick", "place": "The place", "extra": "Also starring"}


def markdown_name(d: date, episode_no: int) -> str:
    return f"{d.isoformat()}-ep{episode_no:02d}.md"


def _y(v) -> str:
    """YAML scalar: JSON strings are valid YAML double-quoted strings."""
    return json.dumps(v, ensure_ascii=False)


def _mark(text: str, highlights: list[str]) -> str:
    for h in sorted(set(highlights), key=len, reverse=True):
        if h and h in text and f"=={h}==" not in text:
            text = text.replace(h, f"=={h}==", 1)
    return text


def markdown(doc: dict) -> str:
    stats = {s["label"]: s["value"] for s in doc.get("stats", [])}
    top_apps = [a["name"] for a in doc.get("top_apps", [])[:5]]
    tags = ["pipestory", "pipestory/episode", f"pipestory/voice/{doc['voice']}"]
    if doc.get("quiet_day"):
        tags.append("pipestory/quiet-day")
    fm = [
        "---",
        f"date: {doc['story_date']}",
        f"episode: {doc['episode_no']}",
        f"title: {_y(doc['title'])}",
        f"dek: {_y(doc['dek'])}",
        f"voice: {doc['voice']}",
        f"mode: {doc.get('mode', 'story')}",
        f"screen_time: {_y(stats.get('on screen', '0m'))}",
        f"top_apps: [{', '.join(_y(a) for a in top_apps)}]",
        f"tags: [{', '.join(tags)}]",
        f"validation: {doc['validation_status']}",
        f"model: {_y(doc.get('model') or '')}",
        f"prompt_version: {_y(doc.get('prompt_version') or '')}",
        "---",
        "",
    ]
    out = fm + [
        f"*Episode {doc['episode_no']} · {doc.get('date_label', doc['story_date'])}*",
        "",
        f"# {doc['title']}",
        "",
        f"*{doc['dek']}*",
        "",
        doc["hook"],
        "",
        f"> **Previously on PipeStory.** {doc['previously_on']}",
        "",
    ]
    if doc.get("cast"):
        out += ["## Starring", ""]
        for c in doc["cast"]:
            det = (doc.get("cast_details") or {}).get(c["cast_id"]) or {}
            n = det.get("appearances")
            extra = f" ({n} episode{'s' if n != 1 else ''})" if n else ""
            out.append(f"- **{ROLE_LABEL.get(c['role'], c['role'])}: {c['name']}**{extra}. {c['line']}")
        out.append("")
    if doc.get("stats"):
        out += ["## The day in numbers", "", " · ".join(f"**{s['value']}** {s['label']}" for s in doc["stats"]), ""]
    times = {b["beat_id"]: b for b in doc.get("beats", [])}
    for a in doc.get("acts", []):
        b = times.get(a["beat_id"], {})
        when = b.get("start", "")
        out += [f"## {when} · {a['kicker']}", "", f"### {a['heading']}", ""]
        for p in a["paragraphs"]:
            out += [_mark(p, a.get("highlights", [])), ""]
        if a.get("receipts"):
            out += ["Receipts: " + " ".join(f"`{r}`" for r in a["receipts"]), ""]
    nt = doc["next_time"]
    if doc.get("commentary"):
        out += ["## Director's commentary", ""]
        for n in doc["commentary"]:
            mood = f" ({n['mood']})" if n.get("mood") else ""
            out += [f"*{n['time']}, {n['kind']} note{mood}*", "", "> " + (n.get("text") or "").replace("\n", "\n> "), ""]
    out += ["## Next time, on PipeStory", "", f"**{nt['heading']}**", "", nt["body"], "", f"*{nt['prediction']}*", ""]
    if doc.get("learned"):
        out += ["## What I've learned about you", ""] + [f"- {x}" for x in doc["learned"]] + [""]
    cov = doc.get("coverage_pct")
    footer = f"Built from gold_daily_metrics for {doc['story_date']}"
    if cov is not None:
        footer += f" · coverage {cov}%"
    footer += f" · {doc.get('secrets_sent', 0)} secrets sent · narrator: {doc.get('model')} ({doc['validation_status']})"
    if doc.get("fallback_reason"):
        footer += f" · template because: {doc['fallback_reason']}"
    out += ["---", "", f"<small>{footer}</small>", ""]
    return "\n".join(out)
