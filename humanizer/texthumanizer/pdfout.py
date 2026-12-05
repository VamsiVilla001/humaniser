"""Render Markdown to a PDF that follows a StyleProfile (read from a reference PDF or Word file)."""
from __future__ import annotations

import os
import re
from pathlib import Path
from xml.sax.saxutils import escape

from . import mdblocks
from .reference import StyleProfile
from .segments import missing_module

FONT_FILES = {   # family -> (regular, bold, italic, bold-italic) in C:\Windows\Fonts
    "Times New Roman": ("times.ttf", "timesbd.ttf", "timesi.ttf", "timesbi.ttf"),
    "Arial": ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"),
    "Calibri": ("calibri.ttf", "calibrib.ttf", "calibrii.ttf", "calibriz.ttf"),
    "Georgia": ("georgia.ttf", "georgiab.ttf", "georgiai.ttf", "georgiaz.ttf"),
    "Verdana": ("verdana.ttf", "verdanab.ttf", "verdanai.ttf", "verdanaz.ttf"),
    "Tahoma": ("tahoma.ttf", "tahomabd.ttf", "tahoma.ttf", "tahomabd.ttf"),
    "Segoe UI": ("segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "segoeuiz.ttf"),
    "Courier New": ("cour.ttf", "courbd.ttf", "couri.ttf", "courbi.ttf"),
}


def _register_font(family: str) -> tuple[str, str]:
    """Register a TrueType family; return (regular font name, note about any substitution)."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for fam in (family, "Times New Roman", "Arial"):
        files = FONT_FILES.get(fam)
        if not files or not all((fonts_dir / f).exists() for f in files):
            continue
        names = [f"{fam}-{s}" for s in ("R", "B", "I", "BI")]
        for n, f in zip(names, files):
            if n not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(n, str(fonts_dir / f)))
        pdfmetrics.registerFontFamily(names[0], normal=names[0], bold=names[1], italic=names[2], boldItalic=names[3])
        return names[0], ("" if fam == family else f"'{family}' not installed, used {fam}")
    return "Times-Roman", f"'{family}' not installed, used built-in Times-Roman (some symbols may be missing)"


def _inline(text: str) -> str:
    return "".join(f"<b>{escape(t)}</b>" if bold else escape(t) for t, bold in mdblocks.inline_parts(text))


def render_pdf(markdown: str, profile: StyleProfile, out: Path, title: str = "") -> tuple[int, str]:
    """Write the PDF. Returns (page count, font note)."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle, XPreformatted
    except ImportError:
        raise missing_module("reportlab", "reportlab") from None

    p = profile
    fam, note = _register_font(p.body_font)
    bold = fam[:-1] + "B" if fam.endswith("-R") else fam
    body = ParagraphStyle("body", fontName=fam, fontSize=p.body_size, leading=p.body_size * p.line_ratio,
                          alignment=TA_JUSTIFY if p.justified else TA_LEFT, spaceAfter=p.space_after)
    hs = list(p.heading_sizes) + [p.body_size] * 3
    heads = {n: ParagraphStyle(f"h{n}", parent=body, fontName=bold, fontSize=hs[n - 1],
                               leading=hs[n - 1] * p.line_ratio, alignment=TA_CENTER if p.heading_centered else TA_LEFT,
                               spaceBefore=p.space_after * (2 if n == 1 else 1), keepWithNext=1) for n in (1, 2, 3)}
    cell = ParagraphStyle("cell", parent=body, alignment=TA_LEFT, spaceAfter=0)
    code = ParagraphStyle("code", parent=body, alignment=TA_LEFT, leftIndent=18)
    avail = p.page_w - p.margin_l - p.margin_r

    story: list = []
    first_table_done = False
    for blk in mdblocks.parse(markdown):
        kind = blk[0]
        if kind == "para":
            story.append(Paragraph(_inline(blk[1]), body))
        elif kind == "pagebreak":
            story.append(PageBreak())
        elif kind == "code":
            story.append(XPreformatted(escape(blk[1]), code))
        elif kind == "heading":
            st = heads[blk[1]]
            if blk[1] == 1 and not story and p.cover_page:
                st = ParagraphStyle("h1cover", parent=st, spaceBefore=60)
            story.append(Paragraph(_inline(blk[2]), st))
        elif kind == "item":
            _, level, bullet, text = blk
            ind = 18 + 18 * level
            story.append(Paragraph(_inline(text), ParagraphStyle(
                "li", parent=body, leftIndent=ind + 6, firstLineIndent=-12, bulletIndent=ind - 6, spaceAfter=3),
                bulletText=bullet))
        elif kind == "table":
            _, rows, header = blk
            ncol = max(len(r) for r in rows)
            plain = [[re.sub(r"[*`]", "", c) for c in row] + [""] * (ncol - len(row)) for row in rows]
            data = [[Paragraph(_inline(("**" + c + "**") if (header and r == 0 and c and "**" not in c) else c), cell)
                     for c in row] + [""] * (ncol - len(row)) for r, row in enumerate(rows)]
            char_w = p.body_size * 0.52               # no word may be wider than its column
            minw = [max(len(w) for r in plain for w in (r[c].split() or [""])) * char_w + 14 for c in range(ncol)]
            weights = [max(8, max(len(r[c]) for r in plain)) for c in range(ncol)]
            spare = max(0.0, avail - sum(minw))
            widths = [m + spare * w / sum(weights) for m, w in zip(minw, weights)]
            k = avail / sum(widths)
            t = Table(data, colWidths=[w * k for w in widths], repeatRows=1 if header else 0, hAlign="CENTER")
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
            story += [t, Spacer(1, p.space_after + 2)]
            if p.cover_page and not first_table_done and len(story) < 12:
                story.append(PageBreak())             # the details table closes the cover page
            first_table_done = True

    def numbers(canvas, doc):
        if not p.page_numbers or (p.cover_page and doc.page == 1):
            return
        pos_y, pos_x = p.page_numbers.split("-")
        y = p.margin_b / 2 if pos_y == "bottom" else p.page_h - p.margin_t / 2
        canvas.setFont(fam, p.body_size)
        txt = str(doc.page)
        if pos_x == "center":
            canvas.drawCentredString(p.page_w / 2, y, txt)
        elif pos_x == "right":
            canvas.drawRightString(p.page_w - p.margin_r, y, txt)
        else:
            canvas.drawString(p.margin_l, y, txt)

    doc = SimpleDocTemplate(str(out), pagesize=(p.page_w, p.page_h), leftMargin=p.margin_l, rightMargin=p.margin_r,
                            topMargin=p.margin_t, bottomMargin=p.margin_b, title=title or Path(out).stem)
    doc.build(story, onFirstPage=numbers, onLaterPages=numbers)
    try:
        import pymupdf
        with pymupdf.open(str(out)) as check:      # close it again: an open handle locks the file on Windows
            pages = len(check)
    except Exception:
        pages = doc.page
    return pages, note
