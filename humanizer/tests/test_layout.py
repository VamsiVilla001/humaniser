import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_humanizer import Base  # noqa: E402  (also sets TEXTHUMANIZER_HOME to a temp folder)
from texthumanizer import mdblocks  # noqa: E402
from texthumanizer.docxout import render_docx  # noqa: E402
from texthumanizer.pdfout import render_pdf  # noqa: E402
from texthumanizer.reference import StyleProfile, analyse  # noqa: E402


class TestMdBlocks(unittest.TestCase):
    def test_blocks(self):
        md = ("# T\n\nPara one\ncontinues *italic* and **bold**.\n\n- a\n  - b\n\n| h1 | h2 |\n|---|---|\n| x | y |\n\n"
              "```\ncode here\n```\n\n<!-- pagebreak -->\n")
        kinds = [b[0] for b in mdblocks.parse(md)]
        self.assertEqual(kinds, ["heading", "para", "item", "item", "table", "code", "pagebreak"])
        para = mdblocks.parse(md)[1][1]
        self.assertEqual(mdblocks.inline_parts(para), [("Para one continues ", False), ("italic", False),
                                                       (" and ", False), ("bold", True), (".", False)])


class TestReferenceAndOutputs(Base):
    def test_pdf_reference_roundtrip(self):
        prof = StyleProfile(body_size=11.0, line_ratio=1.3, margin_l=90.0, margin_r=90.0, margin_t=72.0,
                            margin_b=72.0, justified=False, page_numbers="bottom-right", cover_page=False)
        sentence = "This is a sentence of ordinary prose for the layout test. " * 6
        body = "\n\n".join(f"Paragraph {i}. {sentence}" for i in range(10))
        with tempfile.TemporaryDirectory() as d:
            ref = Path(d) / "ref.pdf"
            render_pdf("# Title\n\n" + body, prof, ref)
            got = analyse(ref)
            self.assertEqual((got.body_size, got.body_font), (11.0, "Times New Roman"))
            self.assertEqual((got.margin_l, got.margin_r), (90.0, 90.0))
            self.assertFalse(got.justified)
            self.assertEqual(got.page_numbers, "bottom-right")

    def test_justified_pdf_reference_is_detected(self):
        sentence = "Justified text spreads each full line out to the right margin evenly. " * 8
        body = "\n\n".join(f"Para {i}. {sentence}" for i in range(6))
        with tempfile.TemporaryDirectory() as d:
            ref = Path(d) / "ref.pdf"
            render_pdf(body, StyleProfile(justified=True), ref)
            self.assertTrue(analyse(ref).justified)

    def test_docx_reference(self):
        import docx
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Cm, Pt
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "ref.docx"
            doc = docx.Document()
            sec = doc.sections[0]
            sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
            sec.left_margin = sec.right_margin = sec.top_margin = sec.bottom_margin = Cm(2.54)
            h = doc.add_paragraph()
            h.add_run("Report title").bold = True
            h.alignment = WD_ALIGN_PARAGRAPH.CENTER
            for _ in range(4):
                p = doc.add_paragraph()
                r = p.add_run("This body paragraph has enough words in it to count as ordinary prose text. " * 3)
                r.font.name, r.font.size = "Arial", Pt(11)
                p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            doc.save(str(f))
            got = analyse(f)
            self.assertEqual((got.body_font, got.body_size), ("Arial", 11.0))
            self.assertTrue(got.justified and got.heading_centered)
            self.assertEqual((got.margin_l, round(got.page_w)), (72.0, 595))
            self.assertEqual(got.page_numbers, "")
        with self.assertRaises(ValueError):
            analyse(Path("x.txt"))

    def test_docx_output_matches_the_layout_it_was_given(self):
        prof = StyleProfile(body_font="Times New Roman", body_size=12.0, line_ratio=1.32, space_after=6.0,
                            justified=True, heading_centered=True, heading_sizes=[16.0, 14.0, 12.0],
                            page_numbers="bottom-center", cover_page=True)
        body = "\n\n".join("Body paragraph %d. %s" % (i, "A sentence of plain prose that fills the line. " * 8)
                         for i in range(6))
        md = ("# TITLE\n\n| | |\n|---|---|\n| **Name** | A Student |\n\n" + body + "\n\n## Q1. A question\n\n" + body)
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "o.docx"
            render_docx(md, prof, out)
            got = analyse(out)
            for k in ("body_font", "body_size", "justified", "heading_centered", "page_numbers", "cover_page"):
                self.assertEqual(getattr(got, k), getattr(prof, k), k)
            self.assertEqual(round(got.line_ratio, 2), 1.32)
            import docx
            runs = [r for p in docx.Document(str(out)).paragraphs for r in p.runs]
            self.assertFalse(any(r.italic for r in runs))          # no italics, ever

    def test_cover_page_ends_after_the_details_table(self):
        import pymupdf
        md = "# TITLE\n\n| | |\n|---|---|\n| **Name** | A Student |\n\n" + "Body text here for the page. " * 30
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "o.pdf"
            pages, _ = render_pdf(md, StyleProfile(cover_page=True), out)
            with pymupdf.open(str(out)) as doc:
                self.assertEqual(pages, 2)
                self.assertIn("A Student", doc[0].get_text())
                self.assertNotIn("Body text", doc[0].get_text())
                self.assertIn("Body text", doc[1].get_text())


if __name__ == "__main__":
    unittest.main()
