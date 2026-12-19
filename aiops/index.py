"""Search over passages. Keyword search (BM25, built into SQLite) plus optional meaning search, merged by rank.

Permissions are applied inside the query, before ranking, so a passage the person may not read is never a candidate.
"""
from __future__ import annotations

import re
import sqlite3
import threading
from dataclasses import dataclass
from typing import Iterable, Protocol

from .corpus import Chunk

STOP = frozenset(
    "a an and are as at be by can could do does for from has have how i if in is it its me my of on or our so than that the their "
    "there this to was we were what when where which who whom whose why will with would you your".split()
)


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float
    rank: int


def keyword_query(question: str) -> str:
    tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9]+", question)]
    keep = [t for t in tokens if t not in STOP and (len(t) > 1 or t.isdigit())]
    seen: list[str] = []
    for t in keep:
        if t not in seen:
            seen.append(t)
    return " OR ".join(f'"{t}"' for t in seen)


class Index:
    def __init__(self, embedder: Embedder | None = None, path: str = ":memory:") -> None:
        self.embedder = embedder
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(
            """
            DROP TABLE IF EXISTS chunks; DROP TABLE IF EXISTS chunk_access; DROP TABLE IF EXISTS fts; DROP TABLE IF EXISTS vectors;
            CREATE TABLE chunks (id TEXT PRIMARY KEY, doc_id TEXT, title TEXT, section TEXT, text TEXT, status TEXT, access TEXT);
            CREATE TABLE chunk_access (chunk_id TEXT, tag TEXT);
            CREATE INDEX chunk_access_tag ON chunk_access (tag);
            CREATE VIRTUAL TABLE fts USING fts5(chunk_id UNINDEXED, content, tokenize = 'porter unicode61 remove_diacritics 2');
            CREATE TABLE vectors (chunk_id TEXT PRIMARY KEY, vec BLOB);
            """
        )
        self._chunks: dict[str, Chunk] = {}

    def build(self, chunks: Iterable[Chunk]) -> None:
        chunks = list(chunks)
        with self._lock, self._db:
            for c in chunks:
                self._chunks[c.id] = c
                self._db.execute("INSERT INTO chunks VALUES (?,?,?,?,?,?,?)", (c.id, c.doc_id, c.title, c.section, c.text, c.status, ",".join(c.access)))
                self._db.executemany("INSERT INTO chunk_access VALUES (?,?)", [(c.id, t) for t in c.access])
                self._db.execute("INSERT INTO fts (chunk_id, content) VALUES (?,?)", (c.id, c.search_text))
        if self.embedder and chunks:
            import numpy as np

            vectors = self.embedder.embed([c.search_text for c in chunks])
            with self._lock, self._db:
                for c, v in zip(chunks, vectors):
                    arr = np.asarray(v, dtype="float32")
                    arr = arr / (np.linalg.norm(arr) or 1.0)
                    self._db.execute("INSERT INTO vectors VALUES (?,?)", (c.id, arr.tobytes()))

    @property
    def has_vectors(self) -> bool:
        return self.embedder is not None

    def _marks(self, tags: list[str]) -> str:
        return ",".join("?" for _ in tags)

    def _bm25(self, question: str, tags: list[str], limit: int) -> list[str]:
        match = keyword_query(question)
        if not match or not tags:
            return []
        sql = (
            "SELECT chunk_id FROM fts WHERE fts MATCH ? "
            f"AND chunk_id IN (SELECT chunk_id FROM chunk_access WHERE tag IN ({self._marks(tags)})) "
            "ORDER BY bm25(fts) LIMIT ?"
        )
        with self._lock:
            return [r[0] for r in self._db.execute(sql, (match, *tags, limit))]

    def _dense(self, question: str, tags: list[str], limit: int) -> list[str]:
        if not self.embedder or not tags:
            return []
        import numpy as np

        sql = (
            "SELECT v.chunk_id, v.vec FROM vectors v WHERE v.chunk_id IN "
            f"(SELECT chunk_id FROM chunk_access WHERE tag IN ({self._marks(tags)}))"
        )
        with self._lock:
            rows = self._db.execute(sql, tags).fetchall()
        if not rows:
            return []
        q = np.asarray(self.embedder.embed_query(question), dtype="float32")
        q = q / (np.linalg.norm(q) or 1.0)
        matrix = np.vstack([np.frombuffer(blob, dtype="float32") for _, blob in rows])
        order = np.argsort(-(matrix @ q))[:limit]
        return [rows[i][0] for i in order]

    def search(self, question: str, tags: Iterable[str], k: int = 6, mode: str = "hybrid") -> list[Hit]:
        tags = sorted(set(tags))
        pool = max(k * 4, 20)
        lists: list[list[str]] = []
        if mode in ("bm25", "hybrid"):
            lists.append(self._bm25(question, tags, pool))
        if mode in ("dense", "hybrid") and self.has_vectors:
            lists.append(self._dense(question, tags, pool))
        if mode not in ("bm25", "dense", "hybrid"):
            raise ValueError(f"unknown search mode {mode!r}")
        scores: dict[str, float] = {}
        for ranked in lists:
            for rank, cid in enumerate(ranked, 1):
                scores[cid] = scores.get(cid, 0.0) + 1.0 / (60 + rank)  # reciprocal rank fusion
        top = sorted(scores, key=lambda c: (-scores[c], c))[:k]
        return [Hit(self._chunks[cid], scores[cid], i) for i, cid in enumerate(top, 1)]


def default_embedder(cache_dir: str) -> Embedder | None:
    """Meaning search needs a small model download on first use. If it is unavailable, keyword search still works."""
    try:
        from fastembed import TextEmbedding
    except Exception:
        return None
    try:
        model = TextEmbedding("BAAI/bge-small-en-v1.5", cache_dir=cache_dir)
    except Exception:
        return None

    class _Fast:
        def embed(self, texts: list[str]) -> list[list[float]]:
            return [list(map(float, v)) for v in model.embed(texts)]

        def embed_query(self, text: str) -> list[float]:
            return [float(x) for x in next(iter(model.query_embed([text])))]

    return _Fast()
