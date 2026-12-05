"""Render Markdown to a Word document that follows a StyleProfile (read from a reference PDF or Word file)."""
from __future__ import annotations

from pathlib import Path

from . import mdblocks
from .reference import _SINGLE, StyleProfile
from .segments import missing_module


def render_docx(markdown: str, profile: StyleProfile, out: Path, title: str = "") -> None:
    try:
        import docx
        from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
        from docx.enum.text import WD_BREAK
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Pt
    except ImportError:
        raise missing_module("docx", "python-docx") from None

    p = profile
    doc = docx.Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Pt(p.page_w), Pt(p.page_h)
    sec.left_margin, sec.right_margin = Pt(p.margin_l), Pt(p.margin_r)
    sec.top_margin, sec.bottom_margin = Pt(p.margin_t), Pt(p.margin_b)
    doc.core_properties.title = title

    normal = doc.styles["Normal"]
    normal.font.name = p.body_font
    normal.font.size = Pt(p.body_size)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), p.body_font)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(p.space_after)
    normal.paragraph_format.line_spacing = round(p.line_ratio / _SINGLE.get(p.body_font, 1.15), 2)

    body_align = AL.JUSTIFY if p.justified else AL.LEFT
    hs = list(p.heading_sizes) + [p.body_size] * 3

    def add_runs(par, text: str, bold_all: bool = False, size: float | None = None) -> None:
        for t, bold in mdblocks.inline_parts(text):
            r = par.add_run(t)
            r.bold = bold or bold_all
            r.italic = False
            if size:
                r.font.size = Pt(size)

    def borders(tbl) -> None:
        b = OxmlElement("w:tblBorders")
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
            e = OxmlElement(f"w:{edge}")
            for k, v in (("val", "single"), ("sz", "6"), ("space", "0"), ("color", "000000")):
                e.set(qn(f"w:{k}"), v)
            b.append(e)
        tbl._tbl.tblPr.append(b)

    first_table_done = False
    started = False
    for blk in mdblocks.parse(markdown):
        kind = blk[0]
        if kind == "para":
            par = doc.add_paragraph()
            par.alignment = body_align
            add_runs(par, blk[1])
        elif kind == "pagebreak":
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        elif kind == "code":
            for line in blk[1].split("\n"):
                par = doc.add_paragraph()
                par.alignment = AL.LEFT
                par.paragraph_format.left_indent = Pt(18)
                par.paragraph_format.space_after = Pt(0)
                par.add_run(line)
            doc.paragraphs[-1].paragraph_format.space_after = Pt(p.space_after)
        elif kind == "heading":
            level = blk[1]
            par = doc.add_paragraph()
            par.alignment = AL.CENTER if p.heading_centered else AL.LEFT
            par.paragraph_format.keep_with_next = True
            par.paragraph_format.space_before = Pt(p.space_after * (2 if level == 1 else 1))
            if level == 1 and not started and p.cover_page:
                par.paragraph_format.space_before = Pt(60)
            add_runs(par, blk[2], bold_all=True, size=hs[level - 1])
        elif kind == "item":
            _, level, bullet, text = blk
            par = doc.add_paragraph()
            par.alignment = body_align
            pf = par.paragraph_format
            pf.left_indent, pf.first_line_indent, pf.space_after = Pt(25 + 18 * level), Pt(-18), Pt(3)
            pf.tab_stops.add_tab_stop(Pt(25 + 18 * level))
            par.add_run(f"{bullet}\t")
            add_runs(par, text)
        elif kind == "table":
            _, rows, header = blk
            ncol = max(len(r) for r in rows)
            tbl = doc.add_table(rows=len(rows), cols=ncol)
            tbl.alignment = 1                               # centred
            borders(tbl)
            for ri, row in enumerate(rows):
                for ci in range(ncol):
                    par = tbl.cell(ri, ci).paragraphs[0]
                    par.alignment = AL.LEFT
                    par.paragraph_format.space_before = par.paragraph_format.space_after = Pt(2)
                    add_runs(par, row[ci] if ci < len(row) else "", bold_all=(header and ri == 0))
                tbl.rows[ri]._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            if header:
                tbl.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
            doc.add_paragraph().paragraph_format.space_after = Pt(2)
            if p.cover_page and not first_table_done and len(doc.paragraphs) < 12:
                doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)   # the details table closes the cover page
            first_table_done = True
        started = True

    if p.page_numbers:
        pos_y, pos_x = p.page_numbers.split("-")
        sec.different_first_page_header_footer = p.cover_page     # no number on the cover page
        part = sec.footer if pos_y == "bottom" else sec.header
        fp = part.paragraphs[0]
        fp.alignment = {"center": AL.CENTER, "right": AL.RIGHT, "left": AL.LEFT}[pos_x]
        run = fp.add_run()
        for typ, txt in (("begin", None), (None, "PAGE"), ("end", None)):
            if typ:
                el = OxmlElement("w:fldChar")
                el.set(qn("w:fldCharType"), typ)
            else:
                el = OxmlElement("w:instrText")
                el.set(qn("xml:space"), "preserve")
                el.text = txt
            run._r.append(el)

    doc.save(str(out))
