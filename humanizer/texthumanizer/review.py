"""Word-level diff used by the review pane."""
from __future__ import annotations

import difflib
import re


def diff_ops(a: str, b: str):
    """Yield (tag, text_in_a, text_in_b) for each run of equal / changed words."""
    ta, tb = re.findall(r"\s+|\S+", a), re.findall(r"\s+|\S+", b)
    sm = difflib.SequenceMatcher(None, ta, tb, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        yield tag, "".join(ta[i1:i2]), "".join(tb[j1:j2])
