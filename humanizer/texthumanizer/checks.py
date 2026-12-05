"""Meaning, number and citation checks on every revision.

"hard" flags mean protected content changed (numbers, citations, URLs, quotations).
A segment with a hard flag is never auto-accepted. "soft" flags are warnings.
"""
from __future__ import annotations

import re
from collections import Counter

NUM_RE = re.compile(r"(?<![\w.])[₹$€£]?\d[\d,]*(?:\.\d+)?%?")
CITE_RES = [re.compile(p) for p in (
    r"\[\d+(?:\s*[,–\-]\s*\d+)*\]",
    r"\([A-Z][A-Za-z'\-]+(?:\s+et al\.?|\s+(?:and|&)\s+[A-Z][A-Za-z'\-]+)?,?\s+\d{4}[a-z]?(?:\s*[;,][^)]*)?\)",
    r"https?://[^\s)\]>\"']+",
    r"\b10\.\d{4,9}/[^\s)\]>\"']+",
)]
NEG_RE = re.compile(r"\b(?:not|no|never|neither|nor|cannot|without)\b|n't\b", re.I)
CONTRAST_RE = re.compile(r"\b(?:but|however|although|though|whereas|yet|despite|nevertheless)\b", re.I)
HEDGES = ("may", "might", "could", "usually", "often", "some", "likely", "approximately", "about", "generally")
PREAMBLES = ("here is", "here's", "sure", "certainly", "of course", "revised:")


def _q(s: str) -> str:
    return s.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")


def _numbers(t: str) -> Counter:
    return Counter(m.group(0).replace(",", "").rstrip(".") for m in NUM_RE.finditer(t))


def _cites(t: str) -> Counter:
    out: Counter = Counter()
    for rx in CITE_RES:
        for m in rx.finditer(t):
            out[m.group(0).rstrip(".,;")] += 1
    return out


def _terms(t: str) -> set:
    out = set()
    for sent in re.split(r"(?<=[.!?])\s+|\n", t):
        toks = re.findall(r"\b[A-Za-z][\w'\-]*\b", sent)
        for i, w in enumerate(toks):
            if (i > 0 and w[0].isupper()) or (len(w) >= 2 and w.isupper()):
                out.add(w)
    return out


def _count_words(t: str, words) -> int:
    return sum(len(re.findall(rf"\b{w}\b", t, re.I)) for w in words)


def _diff(a: Counter, b: Counter) -> tuple[list, list]:
    return sorted((a - b).elements()), sorted((b - a).elements())


def check(original: str, revised: str, guard=None) -> list[dict]:
    """guard: an engine.guard.CopyGuard built from the author's training writing (optional)."""
    flags: list[dict] = []

    def hard(msg): flags.append({"level": "hard", "msg": msg})
    def soft(msg): flags.append({"level": "soft", "msg": msg})

    if guard is not None:
        copied = guard.copied(revised, allow=original)
        if copied: hard("copies wording from your training writing: " + "; ".join(f'"{c}"' for c in copied))

    miss, add = _diff(_numbers(original), _numbers(revised))
    if miss: hard("number(s) missing or changed: " + ", ".join(miss))
    if add: hard("number(s) added: " + ", ".join(add))

    miss, add = _diff(_cites(original), _cites(revised))
    if miss: hard("citation/URL missing or changed: " + ", ".join(miss))
    if add: hard("citation/URL added: " + ", ".join(add))

    rq = _q(revised)
    lost = [s for s in re.findall(r'"([^"\n]{3,}?)"', _q(original)) if s not in rq]
    if lost: hard("quoted text not preserved verbatim: " + "; ".join(f'"{s}"' for s in lost))

    lost_terms = sorted(_terms(original) - _terms(revised))
    if lost_terms: soft("name/term(s) missing: " + ", ".join(lost_terms))

    if len(NEG_RE.findall(original)) != len(NEG_RE.findall(revised)):
        soft("negation count changed (check the meaning has not flipped)")
    if len(CONTRAST_RE.findall(revised)) > len(CONTRAST_RE.findall(original)):
        soft("a contrast word (but / however / although...) was added; the logic between the ideas may have changed")
    if _count_words(revised, HEDGES) < _count_words(original, HEDGES):
        soft("hedging words (may/some/usually...) were removed; a claim may be stronger now")

    for tok, label in (("**", "bold markers"), ("`", "backticks"), ("](", "links")):
        if original.count(tok) != revised.count(tok):
            soft(f"markdown {label} changed")

    wo, wr = len(original.split()), len(revised.split())
    if wo and not 0.6 <= wr / wo <= 1.5:
        soft(f"length changed from {wo} to {wr} words")
    if revised.lower().startswith(PREAMBLES) or "REVISED:" in revised or "CHANGES:" in revised:
        soft("reply looks like it contains model commentary")
    return flags
