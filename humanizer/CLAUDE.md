# CLAUDE.md: Text Humanizer

Behavioural rules for changing this project, following the community "Karpathy-inspired" guidelines
(multica-ai/andrej-karpathy-skills). They favour caution over speed; for a trivial edit, use judgement.

## 1. Think before coding
- State assumptions. If a request has several readings (for example "restructure the application"), say which one
  you are taking, or ask when the choice changes the work.
- Surface trade-offs and push back when something simpler or safer exists.
- Never promise what cannot be delivered. "100% human" is not achievable or measurable; say so.

## 2. Simplicity first
- Write the minimum that solves the request. No features, options or abstractions nobody asked for.
- Standard library first. Add a dependency only when it removes real work (currently python-docx, pymupdf, reportlab).
- If a feature is not used by the app's main flow (my writing, source .md, reference layout, humanise, DOCX + PDF
  output), do not build it. Trimmed on request: HTML review page, terminal review, LanguageTool, the CLI, and
  Word/PDF sources.

## 3. Surgical changes
- Touch only what the request needs. Match the existing style.
- Clean up orphans your own change creates (imports, dead functions). Report unrelated dead code; do not delete it.
- Do not remove or rename a user-visible feature unless asked.
- Never write to the user's real settings or folders from tests (tests set `TEXTHUMANIZER_HOME`).

## 4. Goal-driven execution
- Turn each request into a check that can pass or fail, then loop until it does:
  - layout reader: round-trip a rendered PDF/DOCX and compare the measured values;
  - safety checks: a changed number, citation, URL or quote must produce a hard flag;
  - app: build the window and drive the real flow against a fake or real model.
- Run `python -m unittest discover -s tests` on **both** Python 3.13 and 3.14 (double-clicking `.pyw` uses 3.14).
- Report what was verified and what was not (for example, buttons not click-tested).

## Style engine: rules that must never break (each has a test in `tests/test_engine.py`)
- The author's text is a training **target** only. It is never put in a prompt and never retrieved at writing
  time. No word lists built from it either: that is how the first version leaked the author's words.
- Output that shares a 5-word run with the author's writing gets a hard flag (`engine/guard.py`).
- Numbers, citations, URLs and quotations may not change; training pairs that change numbers are rejected.
- Whole documents are held out for evaluation. A new adapter replaces the current one only if
  `evaluate.should_activate` says so; otherwise the old one stays (rollback).
- Training refuses below `TRAIN_MIN` pairs (it would memorise); the style profile needs `PROFILE_MIN` paragraphs.
- Engine code that imports torch/transformers lives in `engine/model.py`, `train.py`, `serve.py` and inside
  functions of `evaluate.py`, and runs under `.venv` (Python 3.13). The app (Python 3.14) must never import torch.

## Project facts
- Layout: `reference/` (layouts, questions, notes, `my_writing/` = the author's own writing), `gen_md/` (drafts),
  `output/` (finished), `humanizer/` (this app; `engine_data/` holds the database, adapters, model cache).
- The tool rewrites text into the user's own style. It does not target AI detectors.
