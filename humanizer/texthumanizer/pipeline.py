"""One humanising job: split the draft, rewrite each paragraph, check it, then write DOCX and PDF."""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from . import checks
from .export import final_text, write_report
from .rewrite import rewrite
from .segments import Segment, load_segments


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


class Job:
    def __init__(self, workdir: Path, source: Path, options: dict, segments: list[Segment], guard=None):
        self.dir = workdir
        self.source = source
        self.options = options
        self.segments = segments
        self.guard = guard            # CopyGuard over the author's training writing (never sent to the model)

    def save(self) -> None:
        """Keep a copy of the progress so far (state.json) next to the job's files."""
        self.dir.mkdir(parents=True, exist_ok=True)
        data = {"source": str(self.source), "segments": [s.to_dict() for s in self.segments]}
        tmp = self.dir / "state.tmp"
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.dir / "state.json")

    def process(self, seg: Segment) -> None:
        o = self.options
        try:
            revised, note = rewrite(
                seg.original, endpoint=o["endpoint"], model=o["model"], temperature=o["temperature"],
                max_tokens=o["max_tokens"], api_key=o.get("api_key", ""), style_traits=o.get("style_traits", ""))
        except Exception as e:
            seg.status, seg.note = "error", str(e)
            return
        seg.revised, seg.note = revised, note
        if _norm(revised) == _norm(seg.original):
            seg.status, seg.flags = "unchanged", []
            return
        seg.flags = checks.check(seg.original, revised, self.guard)
        seg.status = "needs_review" if any(f["level"] == "hard" for f in seg.flags) else "pending"

    def final_markdown(self) -> str:
        return "".join(final_text(s) + s.sep for s in self.segments)

    def export_documents(self, profile, out_dir: Path, base: str) -> dict:
        """Write <base>.docx and <base>.pdf in the reference layout. Returns paths, page count and notes."""
        from .docxout import render_docx
        from .pdfout import render_pdf
        out_dir.mkdir(parents=True, exist_ok=True)
        md = self.final_markdown()
        docx_path, pdf_path = out_dir / f"{base}.docx", out_dir / f"{base}.pdf"
        render_docx(md, profile, docx_path, title=base)
        pages, note = render_pdf(md, profile, pdf_path, title=base)
        self.dir.mkdir(parents=True, exist_ok=True)
        write_report(self.segments, self.dir / "report.md")
        return {"docx": docx_path, "pdf": pdf_path, "pages": pages, "note": note}

    def summary(self) -> str:
        c = Counter(s.status for s in self.segments)
        return ", ".join(f"{k}: {v}" for k, v in sorted(c.items()))


def new_job(src: Path, workdir: Path, options: dict, include_lists=False, min_words=5, max_words=350,
            guard=None) -> Job:
    job = Job(workdir, src.resolve(), options, load_segments(src, include_lists, min_words, max_words), guard)
    job.save()
    return job
