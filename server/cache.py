"""
Phase 6: In-memory TTL cache for widget config, embeddings, and query results.
No Redis required — pure Python, thread-safe for asyncio (single-threaded event loop).
"""
from __future__ import annotations

import hashlib
import time
from collections import OrderedDict
from typing import Any


class TTLCache:
    """LRU cache with per-entry TTL expiry."""

    def __init__(self, maxsize: int = 1000, ttl: int = 300) -> None:
        self._cache: OrderedDict[str, tuple[Any, float]] = OrderedDict()
        self._maxsize = maxsize
        self._ttl = ttl

    def get(self, key: str) -> Any | None:
        if key in self._cache:
            value, timestamp = self._cache[key]
            if time.time() - timestamp < self._ttl:
                self._cache.move_to_end(key)
                return value
            del self._cache[key]
        return None

    def set(self, key: str, value: Any) -> None:
        if key in self._cache:
            del self._cache[key]
        elif len(self._cache) >= self._maxsize:
            self._cache.popitem(last=False)
        self._cache[key] = (value, time.time())

    def delete(self, key: str) -> None:
        self._cache.pop(key, None)

    def delete_prefix(self, prefix: str) -> None:
        """Remove all entries whose key starts with prefix."""
        stale = [k for k in list(self._cache) if k.startswith(prefix)]
        for k in stale:
            del self._cache[k]

    def clear(self) -> None:
        self._cache.clear()


# ── Cache instances ────────────────────────────────────────────────────────────

# Widget appearance config: keyed by project_id string. TTL 5 min.
widget_config_cache = TTLCache(maxsize=500, ttl=300)

# Embedding vectors: keyed by hash of question text. TTL 1 hour.
embedding_cache = TTLCache(maxsize=2000, ttl=3600)

# Full RAG query responses: keyed by hash of (project_id + question). TTL 10 min.
query_cache = TTLCache(maxsize=1000, ttl=600)


# ── Helpers ────────────────────────────────────────────────────────────────────

def embedding_key(text: str) -> str:
    return "emb:" + hashlib.sha256(text.encode()).hexdigest()


def query_cache_key(project_id: str, question: str) -> str:
    raw = f"{project_id}:{question.lower().strip()}"
    return "q:" + hashlib.sha256(raw.encode()).hexdigest()
