"""SQLite storage: the author's paragraphs, training pairs, corrections (feedback) and trained adapters."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from . import engine_home

SCHEMA = """
CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY, name TEXT UNIQUE, sha TEXT, split TEXT DEFAULT 'train');
CREATE TABLE IF NOT EXISTS paras(id INTEGER PRIMARY KEY, doc_id INTEGER, idx INTEGER, text TEXT,
                                 UNIQUE(doc_id, idx));
CREATE TABLE IF NOT EXISTS pairs(id INTEGER PRIMARY KEY, para_id INTEGER, source TEXT, ai_text TEXT, my_text TEXT,
                                 split TEXT DEFAULT 'train', created TEXT, UNIQUE(source, my_text));
CREATE TABLE IF NOT EXISTS feedback(id INTEGER PRIMARY KEY, input TEXT, generated TEXT, corrected TEXT,
                                    delta TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS adapters(id INTEGER PRIMARY KEY, path TEXT, created TEXT, n_train INTEGER,
                                    metrics TEXT, active INTEGER DEFAULT 0, note TEXT);
"""


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


class Store:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else engine_home() / "engine.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # ---- the author's writing
    def sync_library(self, docs: list[tuple[str, str, list[str]]]) -> None:
        """docs = [(name, sha, paragraphs)]. Replaces changed or removed documents, keeps unchanged ones."""
        seen = set()
        for name, sha, paras in docs:
            seen.add(name)
            row = self.db.execute("SELECT id, sha FROM docs WHERE name=?", (name,)).fetchone()
            if row and row["sha"] == sha:
                continue
            if row:
                self._drop_doc(row["id"])
            doc_id = self.db.execute("INSERT INTO docs(name, sha) VALUES(?,?)", (name, sha)).lastrowid
            self.db.executemany("INSERT INTO paras(doc_id, idx, text) VALUES(?,?,?)",
                                [(doc_id, i, p) for i, p in enumerate(paras)])
        for row in self.db.execute("SELECT id, name FROM docs").fetchall():
            if row["name"] not in seen:
                self._drop_doc(row["id"])
        self._assign_splits()
        self.db.commit()

    def _drop_doc(self, doc_id: int) -> None:
        self.db.execute("DELETE FROM pairs WHERE source='synthetic' AND para_id IN "
                        "(SELECT id FROM paras WHERE doc_id=?)", (doc_id,))
        self.db.execute("DELETE FROM paras WHERE doc_id=?", (doc_id,))
        self.db.execute("DELETE FROM docs WHERE id=?", (doc_id,))

    def _assign_splits(self) -> None:
        """Hold out whole documents for evaluation (unseen topics) once there are at least four."""
        docs = self.db.execute("SELECT id FROM docs ORDER BY sha").fetchall()
        hold = {d["id"] for i, d in enumerate(docs) if len(docs) >= 4 and i % 6 == 0}
        for d in docs:
            split = "eval" if d["id"] in hold else "train"
            self.db.execute("UPDATE docs SET split=? WHERE id=?", (split, d["id"]))
            self.db.execute("UPDATE pairs SET split=? WHERE source='synthetic' AND para_id IN "
                            "(SELECT id FROM paras WHERE doc_id=?)", (split, d["id"]))

    def paragraphs(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT p.id, p.text, d.name AS doc, d.split FROM paras p JOIN docs d ON d.id=p.doc_id "
                               "ORDER BY d.name, p.idx").fetchall()

    def corpus(self) -> list[str]:
        """Everything the author wrote that the engine learns from (used by the copy guard only)."""
        own = [r["text"] for r in self.paragraphs()]
        return own + [r["corrected"] for r in self.db.execute("SELECT corrected FROM feedback").fetchall()]

    # ---- training pairs
    def paras_without_pair(self) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT p.id, p.text, d.split FROM paras p JOIN docs d ON d.id=p.doc_id WHERE p.id NOT IN "
            "(SELECT para_id FROM pairs WHERE source='synthetic' AND para_id IS NOT NULL) ORDER BY p.id").fetchall()

    def add_pair(self, ai_text: str, my_text: str, source: str, para_id: int | None = None,
                 split: str = "train") -> None:
        self.db.execute("INSERT OR REPLACE INTO pairs(para_id, source, ai_text, my_text, split, created) "
                        "VALUES(?,?,?,?,?,?)", (para_id, source, ai_text, my_text, split, _now()))
        self.db.commit()

    def pairs(self, split: str | None = None) -> list[sqlite3.Row]:
        q = "SELECT * FROM pairs" + (" WHERE split=?" if split else "") + " ORDER BY id"
        return self.db.execute(q, (split,) if split else ()).fetchall()

    def eval_is_unseen_topics(self) -> bool:
        return bool(self.db.execute("SELECT 1 FROM docs WHERE split='eval'").fetchone())

    # ---- corrections made by the author in the app (continuous learning)
    def add_feedback(self, original: str, generated: str, corrected: str, delta: dict) -> None:
        self.db.execute("INSERT INTO feedback(input, generated, corrected, delta, created) VALUES(?,?,?,?,?)",
                        (original, generated, corrected, json.dumps(delta), _now()))
        self.add_pair(original, corrected, "correction")       # an approved correction is a training pair

    def feedback(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM feedback ORDER BY id").fetchall()

    # ---- adapters
    def add_adapter(self, path: Path, n_train: int, metrics: dict, note: str = "") -> int:
        cur = self.db.execute("INSERT INTO adapters(path, created, n_train, metrics, note) VALUES(?,?,?,?,?)",
                              (str(path), _now(), n_train, json.dumps(metrics), note))
        self.db.commit()
        return cur.lastrowid

    def activate(self, adapter_id: int) -> None:
        self.db.execute("UPDATE adapters SET active=0")
        self.db.execute("UPDATE adapters SET active=1 WHERE id=?", (adapter_id,))
        self.db.commit()

    def active_adapter(self) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM adapters WHERE active=1").fetchone()

    def adapters(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM adapters ORDER BY id").fetchall()

    def counts(self) -> dict:
        one = lambda q: self.db.execute(q).fetchone()[0]
        last = one("SELECT COALESCE(MAX(created), '') FROM adapters")
        return {"docs": one("SELECT COUNT(*) FROM docs"), "paragraphs": one("SELECT COUNT(*) FROM paras"),
                "pairs": one("SELECT COUNT(*) FROM pairs"),
                "train_pairs": one("SELECT COUNT(*) FROM pairs WHERE split='train'"),
                "eval_pairs": one("SELECT COUNT(*) FROM pairs WHERE split='eval'"),
                "corrections": one("SELECT COUNT(*) FROM feedback"),
                "new_corrections": self.db.execute("SELECT COUNT(*) FROM feedback WHERE created > ?",
                                                   (last,)).fetchone()[0],
                "adapters": one("SELECT COUNT(*) FROM adapters")}
