"""Read the author's writing library and build training pairs from it.

Pair = (AI-sounding version of a paragraph  ->  the paragraph as the author wrote it).
The author's paragraph is always the *target*, so the adapter learns to move text toward the author's style.
"""
from __future__ import annotations

import difflib
import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from .. import checks
from ..segments import missing_module, split_text
from . import MIN_PARA_WORDS, library_dir
from .prompt import AI_STYLE_SYSTEM
from .store import Store


def _paragraphs(path: Path) -> list[str]:
    ext = path.suffix.lower()
    if ext == ".docx":
        try:
            import docx
        except ImportError:
            raise missing_module("docx", "python-docx") from None
        raw = [p.text.strip() for p in docx.Document(str(path)).paragraphs
               if not (p.style is not None and (p.style.name or "").startswith(("Heading", "Title")))]
    else:
        raw = [" ".join(s.original.split()) for s in
               split_text(path.read_text(encoding="utf-8"), min_words=MIN_PARA_WORDS, max_words=400)
               if s.kind == "text"]
    return [p for p in raw if len(p.split()) >= MIN_PARA_WORDS]


def read_library(folder: Path | None = None) -> list[tuple[str, str, list[str]]]:
    """[(file name, content hash, prose paragraphs)] for every .txt / .md / .docx in the library folder."""
    folder = folder or library_dir()
    docs = []
    if folder.is_dir():
        for f in sorted(folder.iterdir()):
            if f.suffix.lower() in (".txt", ".md", ".markdown", ".docx") and not f.name.startswith("~$"):
                paras = _paragraphs(f)
                if paras:
                    docs.append((f.name, hashlib.sha1(f.read_bytes()).hexdigest(), paras))
    return docs


def pair_is_usable(ai_text: str, my_text: str) -> str:
    """Return "" if the generated AI-style text is a fair training input, else the reason it is rejected."""
    if not ai_text.strip():
        return "empty"
    ratio = len(ai_text.split()) / max(len(my_text.split()), 1)
    if not 0.5 <= ratio <= 3.0:              # AI-sounding text is naturally wordier than plain writing
        return f"length ratio {ratio:.1f}"
    if difflib.SequenceMatcher(None, ai_text.lower(), my_text.lower()).ratio() > 0.9:
        return "almost identical to the original"
    if checks._numbers(ai_text) != checks._numbers(my_text):
        return "numbers changed"
    return ""


def build_pairs(store: Store, chat: Callable[[str, str], str],
                progress: Callable[[int, int], None] | None = None, workers: int = 1) -> dict:
    """Make an AI-style input for every paragraph that has none. chat(system, user) -> reply.

    workers > 1 runs the chat calls side by side (for a cloud layer); all database writes stay in this thread.
    """
    todo = store.paras_without_pair()
    made, rejected = 0, []

    def generate(row):
        try:
            return chat(AI_STYLE_SYSTEM, row["text"]).strip().strip('"'), None
        except Exception as e:
            return None, e

    with ThreadPoolExecutor(max(workers, 1)) as pool:
        results = pool.map(generate, [dict(r) for r in todo])        # keeps the order of `todo`
        for n, (row, (ai_text, err)) in enumerate(zip(todo, results), 1):
            if progress:
                progress(n, len(todo))
            if err is not None:
                rejected.append((row["id"], f"model error: {err}"))
                continue
            made += _store_pair(store, row, ai_text, rejected)
    return {"made": made, "rejected": rejected}


def _store_pair(store: Store, row, ai_text: str, rejected: list) -> int:
    """Keep the pair if it passes the quality checks (returns 1), else record why not (returns 0)."""
    why = pair_is_usable(ai_text, row["text"])
    if why:
        rejected.append((row["id"], why))
        return 0
    store.add_pair(ai_text, row["text"], "synthetic", para_id=row["id"], split=row["split"])
    return 1
