"""The printable PDF book of a range of episodes (M6, FR-16), with fpdf2.

A5 pages: a cover, the contents, then one chapter per episode (title, dek,
hook, previously on, acts with their times, the chosen screenshots with their
captions, Director's commentary, next time). Fonts: Georgia on Windows, DejaVu
Serif on Linux, else the PDF core font (text reduced to Latin-1)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

FONT_SETS = [
    # (regular, bold, italic)
    [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", f) for f in ("georgia.ttf", "georgiab.ttf", "georgiai.ttf")],
    ["/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf"],
]


def _fonts() -> list[str] | None:
    for s in FONT_SETS:
        if all(Path(p).exists() for p in s):
            return s
    return None


def write_book(home: Path, eps: list[dict], out: Path, label: str, starred: dict, portfolio: list[dict] | None = None) -> int:
    from fpdf import FPDF  # noqa: PLC0415

    fonts = _fonts()
    from . import i18n  # noqa: PLC0415
    from .config import Config as _C  # noqa: PLC0415

    L = i18n.story_language(_C.load(home))
    T = i18n.translator(L)

    class Book(FPDF):
        def footer(self):
            if self.page_no() > 1:
                self.set_y(-12)
                self.set_font(FAM, "", 8)
                self.set_text_color(120)
                self.cell(0, 6, str(self.page_no()), align="C")

    pdf = Book(format=(148, 210))  # A5 in mm
    pdf.set_margins(16, 16, 16)
    pdf.set_auto_page_break(True, 18)
    pdf.set_title(f"PipeStory {label}")
    pdf.set_author("PipeStory")
    if fonts:
        FAM = "Serif"
        pdf.add_font(FAM, "", fonts[0])
        pdf.add_font(FAM, "B", fonts[1])
        pdf.add_font(FAM, "I", fonts[2])

        def t(s):
            return s or ""
    else:
        FAM = "Times"

        def t(s):
            s = (s or "").replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"').replace("\u2014", "-").replace("\u2013", "-").replace("\u00b7", "-")
            return s.encode("latin-1", "replace").decode("latin-1")

    def para(text, size=10.5, style="", color=20, h=5.2):
        pdf.set_font(FAM, style, size)
        pdf.set_text_color(color)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(0, h, t(text), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1.5)

    # cover
    pdf.add_page()
    pdf.set_y(60)
    pdf.set_font(FAM, "B", 30)
    pdf.cell(0, 14, "PipeStory", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(FAM, "I", 12)
    pdf.cell(0, 8, t(label), align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)
    pdf.set_font(FAM, "", 10)
    pdf.cell(0, 6, t(T("story.book.episodes", count=len(eps))), align="C", new_x="LMARGIN", new_y="NEXT")
    # contents
    pdf.add_page()
    pdf.set_font(FAM, "B", 16)
    pdf.cell(0, 10, t(T("story.book.contents")), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    for e in eps:
        star = " *" if e["story_date"] in starred else ""
        para(T("story.book.episode_line", n=e.get("episode_no"), date=e.get("date_label") or e["story_date"], title=e.get("title")) + star, 10, "", 40, 5)
    from .notes import listing  # noqa: PLC0415
    from .config import Config  # noqa: PLC0415

    cfg = Config.load(home)
    for e in eps:
        pdf.add_page()
        pdf.set_font(FAM, "", 8)
        pdf.set_text_color(90)
        el = e.get("language") or "en"
        pdf.cell(0, 5, t(f"{i18n.t('story.md.episode', el, n=e.get('episode_no')).upper()} - {(e.get('date_label') or e['story_date']).upper()}"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(15)
        pdf.set_font(FAM, "B", 19)
        pdf.multi_cell(0, 9, t(e.get("title")), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1)
        para(e.get("dek"), 11, "I", 70)
        for p in (e.get("hook") or "").split("\n"):
            if p.strip():
                para(p, 11)
        if e.get("previously_on"):
            para(i18n.t("story.book.previously", el) + e["previously_on"], 9.5, "I", 80)
        beats = {b["beat_id"]: b for b in e.get("beats", [])}
        shots = {p["beat_id"]: p for p in e.get("photos", []) if p.get("kind") == "shot" and p.get("image")}
        for a in e.get("acts", []):
            pdf.ln(2)
            pdf.set_font(FAM, "", 8)
            pdf.set_text_color(47, 91, 211)
            when = beats.get(a["beat_id"], {}).get("start", "")
            pdf.cell(0, 5, t(f"{when}  {a.get('kicker', '').upper()}"), new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(15)
            pdf.set_font(FAM, "B", 13)
            pdf.multi_cell(0, 6.5, t(a.get("heading")), new_x="LMARGIN", new_y="NEXT")
            for p in a.get("paragraphs", []):
                para(p)
            sh = shots.get(a["beat_id"])
            if sh:
                img = home / "media" / e["story_date"] / sh["image"]
                if img.exists():
                    try:
                        w = 70
                        x = (pdf.w - w) / 2
                        pdf.image(str(img), x=x, w=w)
                        pdf.ln(2)
                        para(sh.get("caption"), 9.5, "I", 60, 4.5)
                    except Exception:  # noqa: BLE001 - a broken image never stops the book
                        pass
        notes = [n for n in listing(home, cfg, __import__("datetime").date.fromisoformat(e["story_date"])) if n.get("text")]
        if notes:
            pdf.ln(2)
            para(i18n.t("story.book.commentary", el), 12, "B")
            for n in notes:
                para(f"{n['time']} ({n['kind']}{', ' + n['mood'] if n.get('mood') else ''}): \"{n['text']}\"", 10, "I", 50)
        nt = e.get("next_time") or {}
        if nt:
            pdf.ln(2)
            para(i18n.t("story.book.next", el) + (nt.get("heading") or ""), 11, "B")
            para(nt.get("body"), 10)
    if portfolio:  # M7: the accomplishments the owner confirmed in this range
        pdf.add_page()
        para("Portfolio", 18, "B", 15, 9)
        para("What you built and solved, as you confirmed it.", 10, "I", 80)
        for x in portfolio:
            pdf.ln(1.5)
            para(f"{x['date']}  {x['title']}", 11, "B")
            if x.get("summary"):
                para(x["summary"], 10)
            if x.get("skills"):
                para(", ".join(x["skills"]), 9, "I", 80, 4.5)
    pdf.output(str(out))
    return pdf.page_no()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(0)
