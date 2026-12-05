"""Split a Markdown (or text) draft into paragraphs for the model.

Anything that is not plain prose (headings, tables, code, lists, quotations...) becomes a *protected* segment.
Protected segments are never sent to the model and come out untouched.
"""
from __future__ import annotations

import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Segment:
    id: int
    kind: str                      # "text" | "protected"
    original: str
    reason: str = ""               # why it is protected
    revised: str = ""
    note: str = ""                 # model's list of substantive changes / error text
    flags: list = field(default_factory=list)   # [{"level": "hard"|"soft", "msg": str}]
    status: str = "protected"      # protected todo pending needs_review unchanged accepted rejected error
    sep: str = ""                  # blank lines that follow the segment in the source

    def to_dict(self) -> dict:
        return asdict(self)


def missing_module(mod: str, pip_name: str) -> ImportError:
    return ImportError(f"'{mod}' is not installed for this Python ({sys.executable}). "
                       f"Install it with:  \"{sys.executable}\" -m pip install {pip_name}")


def word_count(s: str) -> int:
    return len(s.split())


_FENCE = re.compile(r"^[ \t]*```.*?^[ \t]*```[ \t]*$", re.M | re.S)
_LIST = re.compile(r"([-*+]|\d+[.)])\s")


def _classify_block(block: str, include_lists: bool, min_words: int, max_words: int) -> str:
    """Return a protection reason, or "" if the block is prose to rewrite."""
    s = block.strip()
    if not s:
        return "empty"
    if "\x00F" in block:
        return "code block"
    if s.startswith("---") or re.fullmatch(r"[-*_=]{3,}", s):
        return "rule / front matter"
    if s.startswith("#"):
        return "heading"
    if s.startswith("<!--"):
        return "comment / page break"
    if any(ln.lstrip().startswith("|") for ln in s.splitlines()):
        return "table"
    if s.startswith(">"):
        return "quotation"
    if s.startswith("<") or s.startswith("!["):
        return "html / image"
    if all(ln.startswith(("    ", "\t")) for ln in block.splitlines() if ln.strip()):
        return "indented code"
    if _LIST.match(s) and not include_lists:
        return "list (tick 'Rewrite lists' to include)"
    n = word_count(s)
    if n < min_words:
        return "too short to be prose"
    if n > max_words:
        return f"over {max_words} words (split it or raise the limit)"
    return ""


def split_text(text: str, include_lists=False, min_words=5, max_words=350) -> list[Segment]:
    fences: list[str] = []

    def stash(m):
        fences.append(m.group(0))
        return f"\x00F{len(fences) - 1}\x00"

    masked = _FENCE.sub(stash, text)
    parts = re.split(r"(\n[ \t]*\n+)", masked)
    segs: list[Segment] = []
    for i in range(0, len(parts), 2):
        block = parts[i]
        sep = parts[i + 1] if i + 1 < len(parts) else ""
        restored = re.sub(r"\x00F(\d+)\x00", lambda m: fences[int(m.group(1))], block)
        reason = _classify_block(block, include_lists, min_words, max_words)
        segs.append(Segment(id=len(segs), kind="protected" if reason else "text", original=restored,
                            reason=reason, status="protected" if reason else "todo", sep=sep))
    return segs


def load_segments(path: Path, include_lists=False, min_words=5, max_words=350) -> list[Segment]:
    if path.suffix.lower() not in (".md", ".markdown", ".txt"):
        raise ValueError("Pick a Markdown (.md) or text (.txt) file.")
    return split_text(path.read_text(encoding="utf-8"), include_lists, min_words, max_words)
