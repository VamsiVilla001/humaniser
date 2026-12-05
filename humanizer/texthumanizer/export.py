"""Approved text and a short report. Unapproved segments always fall back to the original."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from .segments import Segment


def final_text(seg: Segment) -> str:
    return seg.revised if seg.status == "accepted" and seg.revised else seg.original


def write_report(segs: list[Segment], path: Path) -> None:
    c = Counter(s.status for s in segs)
    lines = ["# Humanizer report", "", "| Status | Segments |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in sorted(c.items())]
    lines += ["", "## Revisions the model flagged as substantive", ""]
    flagged = [s for s in segs if s.note and s.status == "accepted"]
    lines += [f"- **#{s.id}**: {s.note}" for s in flagged] or ["- none in accepted segments"]
    left = [s for s in segs if s.status in ("pending", "needs_review", "error")]
    if left:
        lines += ["", "## Not approved (original text kept)", ""]
        lines += [f"- #{s.id} ({s.status}): " + "; ".join(f["msg"] for f in s.flags) for s in left]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
