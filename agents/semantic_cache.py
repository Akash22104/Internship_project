"""In-memory semantic answer cache.

Questions are embedded with the same local model used for retrieval; if a new question's
embedding is close enough (cosine >= threshold) to a previously answered one, the cached
answer is returned instantly — no retrieval, reranking, or LLM call.
"""

import math
import threading
import time

from config import SEMANTIC_CACHE_MAX_ENTRIES, SEMANTIC_CACHE_THRESHOLD, get_embeddings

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


def lookup(vector: list[float]) -> dict | None:
    """Return the cached entry most similar to `vector` if above threshold, else None."""
    best, best_score = None, 0.0
    with _lock:
        for entry in _entries:
            score = _cosine(vector, entry["vector"])
            if score > best_score:
                best, best_score = entry, score
    if best and best_score >= SEMANTIC_CACHE_THRESHOLD:
        return best
    return None


def store(vector: list[float], question: str, route: list[str], answer: str, chunks: list[dict]) -> None:
    with _lock:
        _entries.append(
            {
                "vector": vector,
                "question": question,
                "route": route,
                "answer": answer,
                "chunks": chunks,
                "cached_at": time.time(),
            }
        )
        if len(_entries) > SEMANTIC_CACHE_MAX_ENTRIES:
            _entries.pop(0)


def clear() -> None:
    """Drop all cached answers (call after knowledge-base changes)."""
    with _lock:
        _entries.clear()
