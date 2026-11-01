"""User-scoped, expiring in-memory semantic answer cache.

Entries are tagged with the knowledge-base version snapshot they were answered from, so a
document upload or delete in ANY process invalidates this process's cached answers too.
"""

import math
import threading
import time

from config import (
    SEMANTIC_CACHE_MAX_ENTRIES,
    SEMANTIC_CACHE_THRESHOLD,
    SEMANTIC_CACHE_TTL_SECONDS,
    get_embeddings,
)
from ingestion import kb_version

_lock = threading.Lock()
_entries: list[dict] = []


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if not na or not nb:
        return 0.0
    return dot / (na * nb)


def embed(question: str) -> list[float]:
    return get_embeddings().embed_query(question)


def lookup(vector: list[float], scope: str) -> dict | None:
    """Return a fresh same-scope entry similar to ``vector``, if one exists.

    The cache may contain conversation-derived answers, so entries must never be shared
    across users. It is deliberately process-local; callers should treat it solely as a
    latency optimization, not a source of truth.
    """
    best, best_score = None, 0.0
    now = time.time()
    current_kb = kb_version.snapshot()
    with _lock:
        _entries[:] = [
            entry
            for entry in _entries
            if now - entry["cached_at"] < SEMANTIC_CACHE_TTL_SECONDS and entry["kb_snapshot"] == current_kb
        ]
        for entry in _entries:
            if entry["scope"] != scope:
                continue
            score = _cosine(vector, entry["vector"])
            if score > best_score:
                best, best_score = entry, score
    if best and best_score >= SEMANTIC_CACHE_THRESHOLD:
        return best
    return None


def store(
    vector: list[float],
    question: str,
    route: list[str],
    answer: str,
    chunks: list[dict],
    scope: str,
    kb_snapshot: tuple[str, ...] | None = None,
) -> None:
    """Cache an answer. Pass the ``kb_version.snapshot()`` taken BEFORE retrieval so an
    answer built from a knowledge base that changed mid-request is never served later."""
    if kb_snapshot is None:
        kb_snapshot = kb_version.snapshot()
    with _lock:
        _entries.append(
            {
                "vector": vector,
                "question": question,
                "route": route,
                "answer": answer,
                "chunks": chunks,
                "scope": scope,
                "kb_snapshot": kb_snapshot,
                "cached_at": time.time(),
            }
        )
        if len(_entries) > SEMANTIC_CACHE_MAX_ENTRIES:
            _entries.pop(0)


def clear() -> None:
    """Drop all cached answers (call after knowledge-base changes)."""
    with _lock:
        _entries.clear()
