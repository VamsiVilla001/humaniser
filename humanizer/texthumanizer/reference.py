"""Read the layout of a reference PDF: page size, margins, fonts, spacing, alignment."""
from __future__ import annotations

import json
import re
import statistics
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .segments import missing_module

FAMILIES = (("times", "Times New Roman"), ("arial", "Arial"), ("helvet", "Arial"), ("calibri", "Calibri"),
            ("cambria", "Cambria"), ("georgia", "Georgia"), ("verdana", "Verdana"), ("tahoma", "Tahoma"),
            ("segoe", "Segoe UI"), ("garamond", "Garamond"), ("courier", "Courier New"))


@dataclass
class StyleProfile:
    page_w: float = 595.28          # A4, points
    page_h: float = 841.89
    margin_l: float = 72.0
    margin_r: float = 72.0
    margin_t: float = 72.0
    margin_b: float = 72.0
    body_font: str = "Times New Roman"
    body_size: float = 12.0
    line_ratio: float = 1.15        # line pitch / font size
    space_after: float = 6.0
    heading_sizes: list = field(default_factory=lambda: [14.0, 12.0, 12.0])
    heading_centered: bool = False
    justified: bool = True
    page_numbers: str = "bottom-center"    # "", bottom-center, bottom-right, bottom-left, top-...
    cover_page: bool = False
    colour_used: bool = False
    source: str = "default (A4, 1 in margins, Times New Roman 12, justified)"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "StyleProfile":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def summary(self) -> str:
        inch = lambda v: f"{v / 72:.2f}"
        size = "A4" if abs(self.page_w - 595) < 4 and abs(self.page_h - 842) < 4 else \
            "Letter" if abs(self.page_w - 612) < 4 and abs(self.page_h - 792) < 4 else \
            f"{self.page_w:.0f}x{self.page_h:.0f} pt"
        return (f"Source: {self.source}\n"
                f"Page {size}; margins L/R/T/B {inch(self.margin_l)}/{inch(self.margin_r)}/"
                f"{inch(self.margin_t)}/{inch(self.margin_b)} in\n"
                f"Body {self.body_font} {self.body_size:g} pt, line pitch x{self.line_ratio:.2f}, "
                f"space after {self.space_after:g} pt, {'justified' if self.justified else 'left-aligned'}\n"
                f"Headings {', '.join(f'{s:g}' for s in self.heading_sizes)} pt"
                f"{' (centred)' if self.heading_centered else ''}; page numbers: {self.page_numbers or 'none'}; "
                f"cover page: {'yes' if self.cover_page else 'no'}; colour in text: {'yes' if self.colour_used else 'no'}")

    def save(self, path: Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "StyleProfile":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def _family(font: str) -> str:
    f = re.sub(r"^[A-Z]{6}\+", "", font)
    low = f.lower()
    for key, name in FAMILIES:
        if key in low:
            return name
    return re.sub(r"[-,]?(Bold|Italic|Oblique|Regular|MT|PS)+.*$", "", f) or f


def _snap(v: float) -> float:
    q = round(v / 18) * 18            # quarter inch
    return float(q) if abs(v - q) <= 9 else round(v, 1)


def analyse(path: Path) -> StyleProfile:
    """Read the layout of a reference file: a PDF with selectable text, or a Word (.docx) document."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".docx":
        return _analyse_docx(path)
    if ext == ".pdf":
        return _analyse_pdf(path)
    raise ValueError(f"Reference must be a .pdf or .docx file, not '{ext}'.")


# Word's "single" line spacing is the font's own line height; these are the usual ratios (line pitch / size)
_SINGLE = {"Times New Roman": 1.15, "Arial": 1.15, "Calibri": 1.22, "Cambria": 1.17, "Georgia": 1.14,
           "Verdana": 1.22, "Tahoma": 1.21, "Segoe UI": 1.33, "Garamond": 1.12, "Courier New": 1.13}


def _analyse_docx(path: Path) -> StyleProfile:
    try:
        import docx
        from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    except ImportError:
        raise missing_module("docx", "python-docx") from None

    d = docx.Document(str(path))
    sec = d.sections[0]
    prof = StyleProfile(page_w=round(sec.page_width.pt, 2), page_h=round(sec.page_height.pt, 2),
                        margin_l=_snap(sec.left_margin.pt), margin_r=_snap(sec.right_margin.pt),
                        margin_t=_snap(sec.top_margin.pt), margin_b=_snap(sec.bottom_margin.pt),
                        source=path.name)
    root = d.styles.element
    dflt_size = next(iter(root.xpath("w:docDefaults/w:rPrDefault/w:rPr/w:sz/@w:val")), None)
    dflt_font = "Calibri"                      # Word's theme body font when nothing is set explicitly
    dflt_size = float(dflt_size) / 2 if dflt_size else 11.0

    def chain(style):
        while style is not None:
            yield style
            style = style.base_style

    def font_of(run, para):
        name = run.font.name or next((s.font.name for s in chain(para.style) if s.font.name), None)
        size = run.font.size or next((s.font.size for s in chain(para.style) if s.font.size), None)
        return (name or dflt_font), (size.pt if size else dflt_size)

    def para_prop(para, attr):
        v = getattr(para.paragraph_format, attr)
        if v is None:
            v = next((getattr(s.paragraph_format, attr) for s in chain(para.style)
                      if getattr(s.paragraph_format, attr) is not None), None)
        return v

    paras = [p for p in d.paragraphs if p.text.strip()]
    if not paras:
        raise ValueError("The reference document has no text.")

    def is_heading(p) -> bool:
        name = p.style.name or ""
        if name.startswith(("Heading", "Title")):
            return True
        runs = [r for r in p.runs if r.text.strip()]
        return bool(runs) and len(p.text.split()) <= 16 and all(r.bold for r in runs)

    body = [p for p in paras if not is_heading(p) and len(p.text.split()) >= 8] or paras
    cnt = Counter()
    colour = False
    for p in paras:
        for r in p.runs:
            if r.text.strip():
                name, size = font_of(r, p)
                if p in body:
                    cnt[(name, size)] += len(r.text)
                rgb = r.font.color.rgb if r.font.color is not None and r.font.color.type is not None else None
                colour |= bool(rgb and str(rgb) != "000000") or bool(r.font.highlight_color)
    (bfont, bsize), _ = (cnt or Counter({(dflt_font, dflt_size): 1})).most_common(1)[0]
    prof.body_font, prof.body_size, prof.colour_used = _family(bfont), float(bsize), colour

    # line spacing and spacing after paragraphs
    ratios, afters, justified = [], [], []
    for p in body:
        ls = para_prop(p, "line_spacing")
        if ls is None:
            ratios.append(_SINGLE.get(prof.body_font, 1.15))
        elif hasattr(ls, "pt"):                       # exact / at-least spacing in points
            ratios.append(ls.pt / bsize)
        else:                                         # multiple of single
            ratios.append(float(ls) * _SINGLE.get(prof.body_font, 1.15))
        sa = para_prop(p, "space_after")
        afters.append(sa.pt if sa is not None else 0.0)
        al = para_prop(p, "alignment")
        justified.append(al in (AL.JUSTIFY, AL.DISTRIBUTE))
    prof.line_ratio = round(statistics.median(ratios), 2)
    prof.space_after = float(min(24, round(statistics.median(afters))))
    prof.justified = sum(justified) / len(justified) >= 0.5

    # headings
    heads = [p for p in paras if is_heading(p)]
    sizes = set()
    for p in heads:
        runs = [r for r in p.runs if r.text.strip()]
        sz = max((font_of(r, p)[1] for r in runs), default=bsize)
        if sz >= bsize:
            sizes.add(float(sz))
    ordered = sorted(sizes, reverse=True)[:3]
    if ordered:
        prof.heading_sizes = ordered + [float(bsize)] * (3 - len(ordered))
    if heads:
        centred = [para_prop(p, "alignment") == AL.CENTER for p in heads]
        prof.heading_centered = sum(centred) / len(centred) >= 0.5

    # page numbers: a PAGE field in the footer (or header)
    for part, where in ((sec.footer, "bottom"), (sec.header, "top")):
        if "PAGE" in part._element.xml:
            fp = next((p for p in part.paragraphs if "PAGE" in p._p.xml), None)
            al = fp.alignment if fp is not None else None
            side = "center" if al == AL.CENTER else "right" if al == AL.RIGHT else "left"
            prof.page_numbers = f"{where}-{side}"
            break
    else:
        prof.page_numbers = ""

    # cover page: very little text before the first page break
    words = 0
    for p in d.paragraphs:
        if 'w:br w:type="page"' in p._p.xml or "w:pageBreakBefore" in p._p.xml:
            prof.cover_page = 0 < words < 80
            break
        words += len(p.text.split())
    return prof


def _analyse_pdf(path: Path) -> StyleProfile:
    try:
        import pymupdf
    except ImportError:
        try:
            import fitz as pymupdf
        except ImportError:
            raise missing_module("pymupdf", "pymupdf") from None

    doc = pymupdf.open(str(path))
    if len(doc) == 0:
        doc.close()
        raise ValueError("The reference PDF has no pages.")
    W, H = doc[0].rect.width, doc[0].rect.height
    lines, page_words, numbers = [], [], []          # lines: dict per text line
    colour = False
    for pno, page in enumerate(doc):
        words = 0
        for bi, b in enumerate(page.get_text("dict")["blocks"]):
            if b.get("type") != 0:
                continue
            for l in b["lines"]:
                txt = "".join(s["text"] for s in l["spans"]).strip()
                if not txt:
                    continue
                s0 = max(l["spans"], key=lambda s: len(s["text"]))
                x0, y0, x1, y1 = l["bbox"]
                if txt.isdigit() and len(txt) <= 3 and (y0 > H * 0.88 or y0 < H * 0.08):
                    numbers.append((pno, (x0 + x1) / 2, y0))
                    continue
                words += len(txt.split())
                colour |= any(s.get("color", 0) != 0 for s in l["spans"])
                lines.append(dict(p=pno, b=bi, x0=x0, y0=y0, x1=x1, y1=y1, size=round(s0["size"] * 2) / 2,
                                  font=s0["font"], bold=bool(s0["flags"] & 16) or "bold" in s0["font"].lower(),
                                  txt=txt))
        page_words.append(words)
    n_pages = len(doc)
    doc.close()                                      # an open handle would lock the reference file on Windows
    if not lines:
        raise ValueError("No selectable text found in the reference PDF (scanned PDFs are not supported).")

    prof = StyleProfile(page_w=round(W, 2), page_h=round(H, 2), source=Path(path).name, colour_used=colour)

    # body style = most common regular (non-bold) font/size by characters
    cnt = Counter()
    for l in lines:
        if not l["bold"]:
            cnt[(l["size"], _family(l["font"]))] += len(l["txt"])
    (bsize, bfam), _ = (cnt or Counter({(12.0, "Times New Roman"): 1})).most_common(1)[0]
    prof.body_size, prof.body_font = float(bsize), bfam

    # margins from the text extent over all pages
    prof.margin_l = _snap(min(l["x0"] for l in lines))
    prof.margin_r = _snap(W - max(l["x1"] for l in lines))
    prof.margin_t = _snap(min(l["y0"] for l in lines))
    prof.margin_b = _snap(H - max(l["y1"] for l in lines))

    # block structure of body text
    blocks: dict = {}
    for l in lines:
        if l["size"] == bsize and not l["bold"]:
            blocks.setdefault((l["p"], l["b"]), []).append(l)
    pitches, gaps = [], []
    prev = None
    for key in sorted(blocks):
        bl = sorted(blocks[key], key=lambda x: x["y0"])
        for a, b in zip(bl, bl[1:]):
            pitches.append(b["y0"] - a["y0"])
        if prev and prev[0] == key[0]:
            gaps.append(max(0.0, bl[0]["y0"] - prev[1]))
        prev = (key[0], bl[-1]["y1"])
    if pitches:
        prof.line_ratio = round(max(1.0, min(2.0, statistics.median(pitches) / bsize)), 2)
    # justified text: most long lines end exactly at the right margin; ragged text almost never does
    long_lines = [l for l in lines if l["size"] == bsize and not l["bold"] and len(l["txt"].split()) >= 8]
    if len(long_lines) >= 5:
        edge = max(l["x1"] for l in long_lines)
        prof.justified = sum(abs(l["x1"] - edge) < 1.5 for l in long_lines) / len(long_lines) >= 0.45
    # ragged-right text never quite reaches the right margin, so the measured value is too large:
    # when it is within half an inch of the left margin, assume the margins are symmetric
    if not prof.justified and 0 < prof.margin_r - prof.margin_l <= 36:
        prof.margin_r = prof.margin_l
    if gaps:
        prof.space_after = float(min(24, round(statistics.median(gaps))))

    # headings: larger or bold short lines
    heads = [l for l in lines if (l["size"] > bsize + 0.4 or l["bold"]) and len(l["txt"].split()) <= 16]
    sizes = sorted({l["size"] for l in heads if l["size"] >= bsize}, reverse=True)[:3]
    if sizes:
        prof.heading_sizes = [float(s) for s in sizes] + [float(bsize)] * (3 - len(sizes))
    if heads:
        centred = [abs((l["x0"] + l["x1"]) / 2 - W / 2) < 8 for l in heads]
        prof.heading_centered = sum(centred) / len(centred) >= 0.5

    # page numbers
    if len(numbers) >= max(1, n_pages // 2):
        pos_y = "bottom" if statistics.median(n[2] for n in numbers) > H / 2 else "top"
        mx = statistics.median(n[1] for n in numbers)
        pos_x = "center" if abs(mx - W / 2) < 20 else "right" if mx > W / 2 else "left"
        prof.page_numbers = f"{pos_y}-{pos_x}"
    else:
        prof.page_numbers = ""

    # cover page: first page much emptier than the rest
    if n_pages > 1 and statistics.median(page_words[1:]) > 0 and page_words[0] < 0.5 * statistics.median(page_words[1:]):
        prof.cover_page = True
    return prof
