"""Small Markdown reader shared by the PDF and DOCX writers.

Blocks: ("pagebreak",) ("code", text) ("heading", level, text) ("table", rows, has_header)
        ("item", level, bullet, text) ("para", text)
Italics are dropped on purpose: the assignment format allows bold only.
"""
from __future__ import annotations

import re

_TOK = re.compile(r"(\*\*.+?\*\*|`.+?`|(?<!\*)\*[^*\s][^*]*?\*(?!\*))")


def inline_parts(text: str) -> list[tuple[str, bool]]:
    """Split inline Markdown into (text, bold) runs. Italic and code markers are removed."""
    out = []
    for part in _TOK.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append((part[2:-2], True))
        elif part.startswith("`") and part.endswith("`"):
            out.append((part[1:-1], False))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            out.append((part[1:-1], False))
        else:
            out.append((part, False))
    return out


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse(markdown: str) -> list[tuple]:
    lines = markdown.replace("\r\n", "\n").split("\n")
    blocks: list[tuple] = []
    para: list[str] = []
    i, n = 0, len(lines)

    def flush() -> None:
        if para:
            blocks.append(("para", " ".join(s.strip() for s in para)))
            para.clear()

    while i < n:
        raw = lines[i]
        s = raw.strip()
        if not s:
            flush(); i += 1; continue
        if s.startswith("<!--") and "pagebreak" in s:
            flush(); blocks.append(("pagebreak",)); i += 1; continue
        if s.startswith("```"):
            flush(); i += 1; buf = []
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(lines[i]); i += 1
            i += 1
            blocks.append(("code", "\n".join(buf)))
            continue
        if re.fullmatch(r"[-*_=]{3,}", s):
            flush(); i += 1; continue
        m = re.match(r"^(#{1,3})\s+(.*)$", s)
        if m:
            flush(); blocks.append(("heading", len(m.group(1)), m.group(2))); i += 1; continue
        if s.startswith("|"):
            flush(); raw_rows = []
            while i < n and lines[i].strip().startswith("|"):
                raw_rows.append(lines[i]); i += 1
            rows = [_cells(r) for r in raw_rows if not re.match(r"^\|[\s\-:|]+\|$", r.strip())]
            header = any(rows[0])
            blocks.append(("table", rows if header else rows[1:], header))
            continue
        m = re.match(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$", raw)
        if m:
            flush()
            bullet = "•" if m.group(2) in "-*+" else m.group(2)
            blocks.append(("item", min(1, len(m.group(1)) // 2), bullet, m.group(3)))
            i += 1; continue
        para.append(s); i += 1
    flush()
    return blocks
