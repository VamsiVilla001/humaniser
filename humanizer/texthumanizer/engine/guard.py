"""Copied-phrase detection: the engine must never paste sentences from the author's training documents."""
from __future__ import annotations

import re
from typing import Iterable

N = 5     # a run of this many words shared with the training writing counts as copying


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text.lower().replace("’", "'"))


def _grams(ws: list[str], n: int) -> set:
    return {tuple(ws[i:i + n]) for i in range(len(ws) - n + 1)}


class CopyGuard:
    def __init__(self, corpus: Iterable[str], n: int = N):
        self.n = n
        self.grams: set = set()
        for doc in corpus:
            self.grams |= _grams(words(doc), n)

    def copied(self, text: str, allow: str = "") -> list[str]:
        """Phrases of n+ words in `text` that occur in the training writing.

        `allow` is the paragraph being rewritten: wording that was already in it is not a copy.
        """
        if not self.grams:
            return []
        ws = words(text)
        allowed = _grams(words(allow), self.n)
        hits = [i for i in range(len(ws) - self.n + 1)
                if (g := tuple(ws[i:i + self.n])) in self.grams and g not in allowed
                and sum(len(w) > 3 for w in g) >= 2]                 # ignore runs of only tiny common words
        phrases, start, end = [], None, None
        for i in hits:                                               # merge overlapping hits into whole phrases
            if start is not None and i <= end:
                end = i + self.n
            else:
                if start is not None:
                    phrases.append(" ".join(ws[start:end]))
                start, end = i, i + self.n
        if start is not None:
            phrases.append(" ".join(ws[start:end]))
        return phrases

    def overlap(self, text: str) -> float:
        """Share of the text's n-word runs that also occur in the training writing (0 = nothing shared)."""
        g = _grams(words(text), self.n)
        return len(g & self.grams) / len(g) if g else 0.0
