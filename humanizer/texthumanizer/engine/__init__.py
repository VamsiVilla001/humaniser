"""Personal style engine.

It learns writing patterns from the author's own documents with a LoRA adapter on a small language model.
The documents are training targets only: nothing is retrieved from them at writing time, and a copy guard
rejects any output that reuses their phrases.
"""
from __future__ import annotations

import os
from pathlib import Path

_APP_DIR = Path(__file__).resolve().parents[2]            # .../humanizer

BASE_MODEL = "Qwen/Qwen2.5-3B-Instruct"
PROFILE_MIN = 10      # paragraphs of the author's writing before the style measurements mean much
TRAIN_MIN = 50        # training pairs before a first (experimental) adapter may be trained
MIN_PARA_WORDS = 25   # shorter paragraphs carry too little style to learn from


def engine_home() -> Path:
    """Database, adapters and model cache."""
    return Path(os.environ.get("STYLE_ENGINE_HOME") or _APP_DIR / "engine_data")


def library_dir() -> Path:
    """Folder holding the author's own writing (.txt, .md, .docx)."""
    return Path(os.environ.get("STYLE_ENGINE_LIBRARY") or _APP_DIR.parent / "reference" / "my_writing")
