"""Measure how a person writes. Only numbers leave this module: never the author's words."""
from __future__ import annotations

import re
import statistics

PROMPTS = (
    "Explain to a classmate why a sample can be used to draw conclusions about a whole population. "
    "Use an example from your own life or work.",
    "Describe a time a project or task went wrong at work. Say what happened, why, and what you changed afterwards.",
    "Should a manager trust data or experience when making a decision? Argue one side and say why.",
    "Free choice: write about anything you know well, the way you would write an assignment answer.",
)
MIN_WORDS, GOOD_WORDS = 120, 250

_CONTRACTION = re.compile(r"\b(?:\w+n't|\w+'(?:re|ve|ll|d|m)|(?:it|that|there|here|what|who|he|she|let)'s)\b", re.I)
_FIRST = re.compile(r"\b(?:I|me|my|mine|we|us|our|ours)\b", re.I)
_PASSIVE = re.compile(r"\b(?:is|are|was|were|be|been|being)\s+\w+(?:ed|en)\b", re.I)


def analyse_voice(text: str) -> dict:
    text = text.strip()
    words = re.findall(r"[A-Za-z0-9]+(?:['’][A-Za-z]+)?", text)
    sentences = [s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if re.search(r"[A-Za-z]", s)]
    lens = [len(re.findall(r"[A-Za-z0-9']+", s)) for s in sentences] or [0]
    n = max(len(words), 1)
    per100 = lambda c: round(100 * c / n, 1)
    return {
        "words": len(words),
        "sentences": len(sentences),
        "paragraphs": len([p for p in re.split(r"\n\s*\n", text) if p.strip()]),
        "avg_sentence": round(statistics.mean(lens), 1),
        "longest_sentence": max(lens),
        "sentence_spread": round(statistics.pstdev(lens), 1) if len(lens) > 1 else 0.0,
        "avg_word_len": round(sum(len(w) for w in words) / n, 2),
        "contractions_per100": per100(len(_CONTRACTION.findall(text))),
        "first_person_per100": per100(len(_FIRST.findall(text))),
        "passive_per100": per100(len(_PASSIVE.findall(text))),
        "questions": text.count("?"),
        "dashes_semicolons": len(re.findall(r"[;—–]| - ", text)),
    }


def describe(v: dict) -> list[str]:
    """Plain-language reading of the measurements, one line per trait."""
    a = v["avg_sentence"]
    out = [f"Sentences: {'short' if a < 12 else 'medium' if a <= 20 else 'long'} "
           f"(average {a:g} words, longest {v['longest_sentence']}).",
           ("Rhythm: you vary sentence length a lot." if v["sentence_spread"] >= 8 else
            "Rhythm: your sentences are fairly even in length."),
           f"Vocabulary: {'plain, everyday' if v['avg_word_len'] < 4.6 else 'fairly formal'} "
           f"(average word {v['avg_word_len']:g} letters)."]
    c = v["contractions_per100"]
    out.append("Contractions: " + ("you use them freely." if c >= 1.5 else "you use some." if c >= 0.4 else
                                    "you almost never use them (formal)."))
    f = v["first_person_per100"]
    out.append("Voice: " + ("often first person (I / we)." if f >= 2 else "occasionally first person." if f >= 0.5
                            else "impersonal, little first person."))
    p = v["passive_per100"]
    out.append("Passive voice: " + ("frequent." if p >= 1.5 else "occasional." if p >= 0.4 else "rare."))
    return out


def traits_line(v: dict) -> str:
    """One compact line for the model prompt."""
    a = v["avg_sentence"]
    return (f"sentences average about {a:g} words; "
            f"{'uses contractions' if v['contractions_per100'] >= 0.4 else 'avoids contractions'}; "
            f"{'often writes in first person' if v['first_person_per100'] >= 2 else 'mostly impersonal'}; "
            f"{'plain, everyday vocabulary' if v['avg_word_len'] < 4.6 else 'fairly formal vocabulary'}; "
            f"{'passive voice is common' if v['passive_per100'] >= 1.5 else 'prefers active voice'}")


def length_advice(words: int) -> str:
    if words < MIN_WORDS:
        return f"{words} words. Too short to learn from: aim for {GOOD_WORDS}-400."
    if words < GOOD_WORDS:
        return f"{words} words. Usable; {GOOD_WORDS}-400 gives a better match."
    return f"{words} words. Good length."
