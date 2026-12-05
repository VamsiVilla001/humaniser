"""Jev (TypeSafe System-One evaluator) as a second judge of held-out rewrites. Advice only: it never overrides
the measured metrics or the rollback rule.

Jev is a cloud service, so this is opt-in (`train --jev`): it receives the held-out input paragraphs and the
rewrites, plus *measurements* of the author's style. The author's other writing is never sent.
The key is read from JEV_KEY_FILE (default D:\\Project KK\\secrets\\jev.txt) and never printed.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

URL = "https://api.typesafe.ai/v1/systemone"
KEY_FILE = Path(os.environ.get("JEV_KEY_FILE", r"D:\Project KK\secrets\jev.txt"))

QUESTIONS = {
    "meaning": {"type": "noul", "instructions": "Does state.rewrite state the same facts and claims as state.input, "
                                                "with nothing added and nothing lost?"},
    "plain": {"type": "noul", "instructions": "Is state.rewrite written in plainer, more natural human language "
                                              "than state.input?"},
    "style": {"type": "noul", "instructions": "Does state.rewrite fit the writing style described in "
                                              "state.author_style?"},
}


def available() -> bool:
    return KEY_FILE.is_file() and KEY_FILE.stat().st_size > 0


def ask(state: dict, questions: dict = QUESTIONS, timeout: int = 180) -> dict:
    """One request; returns {question: yes-probability} or {"error": ...}."""
    key = KEY_FILE.read_text(encoding="utf-8").strip()
    body = json.dumps({"model": os.environ.get("JEV_MODEL", "jev-latest"), "state": state,
                       "questions": questions}).encode()
    req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json",
                                                          "Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            answers = json.loads(r.read().decode()).get("answers") or {}
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        return {"error": str(getattr(e, "reason", e))[:200]}
    return {q: round(float(a["noul"]), 3) for q, a in answers.items() if isinstance(a, dict) and "noul" in a}


def review(samples: list[dict], author_style: str, ask_fn=ask) -> dict:
    """samples: [{"input", "output", "target"}] from evaluate.run.

    Two controls per sample check that Jev discriminates before its answers are used:
      target  = the author's own paragraph as the "rewrite": meaning must read as kept
      echo    = the input returned unchanged: must not read as plainer
    """
    rows, controls_ok = [], 0
    for s in samples:
        base = {"input": s["input"], "author_style": author_style}
        got = ask_fn({**base, "rewrite": s["output"]})
        tgt = ask_fn({**base, "rewrite": s["target"]}, {"meaning": QUESTIONS["meaning"]})
        echo = ask_fn({**base, "rewrite": s["input"]}, {"plain": QUESTIONS["plain"]})
        ok = tgt.get("meaning", 0) >= 0.5 and echo.get("plain", 1) < 0.5
        controls_ok += ok
        rows.append({"rewrite": got, "control_target_meaning": tgt.get("meaning"),
                     "control_echo_plain": echo.get("plain"), "controls_ok": ok})
    errors = [r["rewrite"]["error"] for r in rows if "error" in r["rewrite"]]
    trusted = bool(samples) and not errors and controls_ok == len(samples)
    mean = lambda q: round(sum(r["rewrite"].get(q, 0) for r in rows) / max(len(rows), 1), 3)
    return {"trusted": trusted, "controls_ok": f"{controls_ok}/{len(samples)}", "errors": errors[:3],
            "meaning": mean("meaning"), "plain": mean("plain"), "style": mean("style"), "rows": rows}
