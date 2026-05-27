"""
Semantic query cache — embedding-distance keyed answer cache.

Most chatbot traffic is a long tail of repeated/paraphrased questions:
  "What is NPT-001?" / "tell me about NPT-001" / "Explain NPT-001 please"

The legacy ``query_cache`` keyed on raw question text — those three would all
be cache misses. This cache keys on the query embedding and matches via
cosine similarity, so semantically-equivalent paraphrases hit the same
cached answer at **zero LLM cost** (one embedding call only, which already
happened for retrieval anyway).

Invalidation strategy:
  * **TTL** per entry (default 1 hour) — bounds staleness.
  * **Knowledge-base version tag** per project — when a document is uploaded,
    deleted, or reprocessed, the project's KB version bumps and every cached
    entry tagged with the old version is invalidated on lookup.

Storage: in-process LRU (asyncio-safe). Per-project sub-caches so a busy
project doesn't evict a quiet project's entries.
"""
from __future__ import annotations

import asyncio
import logging
import math
import time
from dataclasses import dataclass, field
from typing import Optional
from uuid import UUID

logger = logging.getLogger(__name__)


# Similarity threshold for a cache hit. Calibrated against
# text-embedding-3-small on Q&A traffic:
#   * 0.92+: paraphrases of the same question land here reliably
#   * < 0.85: false positives (different questions w/ shared topic)
SEMANTIC_CACHE_THRESHOLD = 0.92

# Per-project entry cap. Evicts oldest by access time when exceeded.
PER_PROJECT_MAX_ENTRIES = 200

# Soft TTL — entries older than this are evicted on lookup. Still subject
# to KB-version invalidation, which fires immediately on doc changes.
DEFAULT_TTL_SECONDS = 3600  # 1 hour


@dataclass
class CacheEntry:
    embedding: list[float]
    answer: str
    sources: list[str]
    question: str
    rag_tier: int
    max_similarity: Optional[float]
    kb_version: int
    stored_at: float = field(default_factory=time.monotonic)
    accessed_at: float = field(default_factory=time.monotonic)


def _cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity for two same-length float lists. Returns 0.0 if
    either vector is empty or zero-norm. Pure-Python — small vectors (<2000
    dims) are fast enough not to need numpy here."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    denom = math.sqrt(na) * math.sqrt(nb)
    if denom == 0.0:
        return 0.0
    return dot / denom


# Per-project KB version counter. Bumped by ``bump_kb_version`` when a doc
# is added/removed/reprocessed; the cache lookup uses this to drop entries
# tagged with stale versions.
_kb_versions: dict[UUID, int] = {}


def bump_kb_version(project_id: UUID) -> None:
    """Invalidate every cached entry for ``project_id`` on next lookup.

    Cheap operation — just increments a counter. The actual eviction
    happens lazily when entries fail their version check.
    """
    _kb_versions[project_id] = _kb_versions.get(project_id, 0) + 1
    logger.info(
        "semantic_cache: KB version bumped for project %s -> %s",
        project_id, _kb_versions[project_id],
    )


def get_kb_version(project_id: UUID) -> int:
    return _kb_versions.get(project_id, 0)


# Per-project entry stores. ``asyncio.Lock`` per project so concurrent
# lookups on the same project don't race; different projects don't block
# each other.
_stores: dict[UUID, list[CacheEntry]] = {}
_locks: dict[UUID, asyncio.Lock] = {}


def _lock_for(project_id: UUID) -> asyncio.Lock:
    lock = _locks.get(project_id)
    if lock is None:
        lock = asyncio.Lock()
        _locks[project_id] = lock
    return lock


@dataclass
class CacheHit:
    answer: str
    sources: list[str]
    matched_question: str
    similarity: float
    original_tier: int


async def lookup(
    *,
    project_id: UUID,
    query_embedding: list[float],
    threshold: float = SEMANTIC_CACHE_THRESHOLD,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> Optional[CacheHit]:
    """Return a CacheHit when the most similar cached entry crosses
    ``threshold`` AND is not stale. None otherwise.

    ``query_embedding`` must come from the same embedding model used at
    cache-store time (currently text-embedding-3-small, 1536-d).
    """
    if not query_embedding:
        return None
    entries = _stores.get(project_id)
    if not entries:
        return None
    current_kb = _kb_versions.get(project_id, 0)
    now = time.monotonic()

    async with _lock_for(project_id):
        best: Optional[CacheEntry] = None
        best_sim = 0.0
        # Walk + filter in one pass. Drop stale-version + TTL-expired
        # entries while we're here.
        keep: list[CacheEntry] = []
        for e in entries:
            if e.kb_version != current_kb:
                continue
            if (now - e.stored_at) > ttl_seconds:
                continue
            keep.append(e)
            sim = _cosine(query_embedding, e.embedding)
            if sim > best_sim:
                best_sim = sim
                best = e
        _stores[project_id] = keep

        if best is None or best_sim < threshold:
            return None
        best.accessed_at = now
        logger.info(
            "semantic_cache: HIT project=%s sim=%.3f matched_q=%r",
            project_id, best_sim, best.question[:80],
        )
        return CacheHit(
            answer=best.answer,
            sources=list(best.sources or []),
            matched_question=best.question,
            similarity=best_sim,
            original_tier=best.rag_tier,
        )


async def store(
    *,
    project_id: UUID,
    question: str,
    query_embedding: list[float],
    answer: str,
    sources: list[str],
    rag_tier: int,
    max_similarity: Optional[float] = None,
) -> None:
    """Cache an answer for future semantically-similar queries. Cap-evicts
    by oldest-access if the per-project store exceeds the size limit.

    Intentionally tolerant: anything that prevents store (no embedding,
    empty answer) is a no-op rather than an error.
    """
    if not query_embedding or not answer or not answer.strip():
        return
    kb_version = _kb_versions.get(project_id, 0)
    entry = CacheEntry(
        embedding=query_embedding,
        answer=answer,
        sources=list(sources or []),
        question=question,
        rag_tier=rag_tier,
        max_similarity=max_similarity,
        kb_version=kb_version,
    )
    async with _lock_for(project_id):
        store = _stores.setdefault(project_id, [])
        store.append(entry)
        # Cap-evict oldest-access entries when over the per-project limit.
        if len(store) > PER_PROJECT_MAX_ENTRIES:
            store.sort(key=lambda e: e.accessed_at, reverse=True)
            del store[PER_PROJECT_MAX_ENTRIES:]


def reset_for(project_id: UUID) -> None:
    """Drop all cached entries for a project. Used by tests + the admin
    'rebuild knowledge base' action."""
    _stores.pop(project_id, None)


def stats(project_id: UUID) -> dict:
    """Read-only snapshot of cache state for the project (for the admin
    console / debugging)."""
    entries = _stores.get(project_id, [])
    current_kb = _kb_versions.get(project_id, 0)
    fresh = sum(1 for e in entries if e.kb_version == current_kb)
    return {
        "entries_total": len(entries),
        "entries_fresh": fresh,
        "kb_version": current_kb,
    }
