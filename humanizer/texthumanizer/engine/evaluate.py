"""Score a model on held-out pairs and decide whether a new adapter may replace the current one.

Measured per held-out paragraph:
  meaning   cosine similarity between the input and the rewrite (Sentence Transformers)
  facts     no number, citation or quotation changed
  copying   no run of words taken from the author's training writing
and overall:
  style_distance   how far the rewrites' measured style is from the author's own (lower = closer)
"""
from __future__ import annotations

from .. import checks
from ..voice import analyse_voice
from .guard import CopyGuard

MEANING_MIN = 0.70
_SCALE = {"avg_sentence": 25.0, "avg_word_len": 6.0, "contractions_per100": 5.0, "first_person_per100": 5.0,
          "passive_per100": 3.0}


def style_distance(texts: list[str], own_texts: list[str]) -> float:
    a, b = analyse_voice("\n\n".join(texts)), analyse_voice("\n\n".join(own_texts))
    return round(sum(abs(a[k] - b[k]) / s for k, s in _SCALE.items()) / len(_SCALE), 4)


def score(inputs: list[str], outputs: list[str], similarities: list[float], own_texts: list[str],
          guard: CopyGuard) -> dict:
    """Pure scoring: takes the rewrites and their meaning similarities, returns the metrics."""
    passed = facts = copies = 0
    for src, out, sim in zip(inputs, outputs, similarities):
        fact_ok = not any(f["level"] == "hard" for f in checks.check(src, out))
        copied = bool(guard.copied(out, allow=src))
        facts += fact_ok
        copies += copied
        passed += fact_ok and not copied and sim >= MEANING_MIN and bool(out.strip())
    n = max(len(inputs), 1)
    return {"n": len(inputs), "pass_rate": round(passed / n, 3), "facts_ok": round(facts / n, 3),
            "meaning": round(sum(similarities) / n, 3), "copied": copies,
            "style_distance": style_distance(outputs, own_texts) if any(o.strip() for o in outputs) else 9.0}


def should_activate(new: dict, ref: dict) -> tuple[bool, str]:
    """ref = the adapter in use now, or the plain base model if none. A worse adapter is kept out (rollback)."""
    if new["copied"]:
        return False, f"rejected: {new['copied']} held-out rewrite(s) copied wording from the training writing"
    if new["pass_rate"] < ref["pass_rate"] - 0.02:
        return False, (f"rejected: fewer rewrites keep meaning and facts ({new['pass_rate']:.0%} vs "
                       f"{ref['pass_rate']:.0%})")
    if new["style_distance"] >= ref["style_distance"]:
        return False, (f"rejected: not closer to your style (distance {new['style_distance']:.3f} vs "
                       f"{ref['style_distance']:.3f})")
    return True, (f"accepted: {new['pass_rate']:.0%} keep meaning and facts, style distance "
                  f"{new['style_distance']:.3f} (was {ref['style_distance']:.3f})")


def run(model, tok, pairs: list, own_texts: list[str], guard: CopyGuard, log=print) -> dict:
    """Rewrite every held-out input with the given model and score the result."""
    from sentence_transformers import SentenceTransformer, util

    from .model import generate

    inputs = [p["ai_text"] for p in pairs]
    outputs = []
    for i, text in enumerate(inputs, 1):
        outputs.append(generate(model, tok, text, temperature=0.0))
        log(f"  evaluated {i}/{len(inputs)}")
    embedder = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2", device="cpu")
    a = embedder.encode(inputs, convert_to_tensor=True)
    b = embedder.encode(outputs, convert_to_tensor=True)
    sims = [float(util.cos_sim(a[i], b[i])) for i in range(len(inputs))]
    metrics = score(inputs, outputs, sims, own_texts, guard)
    metrics["samples"] = [{"input": i, "output": o, "target": p["my_text"], "sim": round(s, 3)}
                          for i, o, p, s in zip(inputs, outputs, pairs, sims)]
    return metrics
