"""Markdown export (FR-13): stories/YYYY-MM-DD-epNN.md with Obsidian frontmatter.
Highlights use Obsidian's ==mark== syntax; receipts are inline code chips."""

from __future__ import annotations

import json
from datetime import date

from .. import i18n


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
    """In the episode's own language (`doc.language`, English for older episodes);
    the frontmatter keys stay English so Obsidian queries keep working."""
    lang = doc.get("language") or "en"
    T = i18n.translator(lang)
    roles = i18n.get("story.roles", lang)
    screen = next((s["value"] for s in doc.get("stats", []) if s.get("id") == "screen" or s.get("label") == "on screen"), "0m")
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
        f"language: {lang}",
        *([f"storyteller: {_y(doc['soul']['name'])}", f"soul_hash: {doc['soul'].get('hash', '')}"] if doc.get("soul") else []),
        f"mode: {doc.get('mode', 'story')}",
        f"screen_time: {_y(screen)}",
        f"top_apps: [{', '.join(_y(a) for a in top_apps)}]",
        f"tags: [{', '.join(tags)}]",
        f"validation: {doc['validation_status']}",
        f"model: {_y(doc.get('model') or '')}",
        f"prompt_version: {_y(doc.get('prompt_version') or '')}",
        "---",
        "",
    ]
    out = fm + [
        f"*{T('story.md.episode', n=doc['episode_no'])} · {doc.get('date_label', doc['story_date'])}*",
        "",
        f"# {doc['title']}",
        "",
        f"*{doc['dek']}*",
        "",
        doc["hook"],
        "",
        f"> **{T('story.md.previously')}** {doc['previously_on']}",
        "",
    ]
    if doc.get("cast"):
        out += [f"## {T('story.md.starring')}", ""]
        for c in doc["cast"]:
            det = (doc.get("cast_details") or {}).get(c["cast_id"]) or {}
            n = det.get("appearances")
            extra = f" ({T('story.md.appearances', count=n)})" if n else ""
            out.append(f"- **{roles.get(c['role'], c['role'])}: {c['name']}**{extra}. {c['line']}")
        out.append("")
    if doc.get("stats"):
        out += [f"## {T('story.md.day_numbers')}", "", " · ".join(f"**{s['value']}** {s['label']}" for s in doc["stats"]), ""]
    times = {b["beat_id"]: b for b in doc.get("beats", [])}
    for a in doc.get("acts", []):
        b = times.get(a["beat_id"], {})
        when = b.get("start", "")
        out += [f"## {when} · {a['kicker']}", "", f"### {a['heading']}", ""]
        for p in a["paragraphs"]:
            out += [_mark(p, a.get("highlights", [])), ""]
        if a.get("receipts"):
            out += [f"{T('story.md.receipts')}: " + " ".join(f"`{r}`" for r in a["receipts"]), ""]
    nt = doc["next_time"]
    if doc.get("in_your_words"):  # 0.18: the person's own words, quoted and answered
        out += [f"## {T('story.md.in_your_words')}", ""]
        for w in doc["in_your_words"]:
            out += ["> " + w["quote"].replace("\n", "\n> "), "", w["reply"], ""]
    if doc.get("lenses"):
        labels = i18n.get("story.template.lens.labels", lang)
        out += [f"## {T('story.md.lenses')}", ""]
        for x in doc["lenses"]:
            out += [f"### {labels.get(x['lens_id'], x['lens_id'])} · {x['heading']}", ""]
            for p in x["paragraphs"]:
                out += [p, ""]
            if x.get("guess"):
                out += [f"*{T('story.md.guess')}: {x['guess']}*", ""]
            if x.get("receipts"):
                out += [f"{T('story.md.receipts')}: " + " ".join(f"`{r}`" for r in x["receipts"]), ""]
    if doc.get("question"):
        out += [f"## {T('story.md.question')}", "", f"**{doc['question']}**", ""]
    if doc.get("commentary"):
        out += [f"## {T('story.md.commentary')}", ""]
        kinds = i18n.get("story.md.note_kind", lang)
        for n in doc["commentary"]:
            mood = f" ({n['mood']})" if n.get("mood") else ""
            out += [f"*{n['time']}, {kinds.get(n['kind'], n['kind'])}{mood}*", "", "> " + (n.get("text") or "").replace("\n", "\n> "), ""]
    snd = doc.get("soundtrack") or {}
    if snd.get("tracks"):  # 0.15 music
        out += [f"## {T('story.md.soundtrack')}", "", f"*{T('story.md.soundtrack_listened', time=snd.get('listened', ''))}*", ""]
        for x in snd["tracks"]:
            by = f" — {x['artist']}" if x.get("artist") else ""
            out.append(f"- {x['start']} · \"{x['title']}\"{by} ({x['app']})")
        out.append("")
    out += [f"## {T('story.md.next')}", "", f"**{nt['heading']}**", "", nt["body"], "", f"*{nt['prediction']}*", ""]
    if doc.get("learned"):
        out += [f"## {T('story.md.learned')}", ""] + [f"- {x}" for x in doc["learned"]] + [""]
    cov = doc.get("coverage_pct")
    footer = T("story.md.footer", date=doc["story_date"])
    if cov is not None:
        footer += " · " + T("story.md.coverage", pct=cov)
    footer += " · " + T("story.md.secrets", n=doc.get("secrets_sent", 0)) + " · " + T("story.md.narrator", model=doc.get("model"), status=doc["validation_status"])
    if doc.get("soul"):
        footer += " · " + T("story.md.told_by", name=doc["soul"]["name"])
    if doc.get("fallback_reason"):
        footer += " · " + T("story.md.template_because", reason=doc["fallback_reason"])
    out += ["---", "", f"<small>{footer}</small>", ""]
    return "\n".join(out)
