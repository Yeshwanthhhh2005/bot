"""
Cache: in-memory TTLCache (default) with optional async Redis backend.
Set REDIS_URL to enable Redis (e.g. redis://localhost:6379/0).
Falls back to in-memory TTLCache when Redis is unavailable or not configured.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from collections import OrderedDict
from typing import Any

logger = logging.getLogger(__name__)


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


# ── Redis singleton ────────────────────────────────────────────────────────────

_redis_client: Any = None
_redis_checked: bool = False


def _get_redis_client() -> Any:
    """Return a redis.asyncio.Redis client or None if Redis is not configured."""
    global _redis_client, _redis_checked
    if _redis_checked:
        return _redis_client
    _redis_checked = True
    url = os.environ.get("REDIS_URL", "")
    if not url:
        return None
    try:
        import redis.asyncio as aioredis  # type: ignore[import]
        _redis_client = aioredis.from_url(url, decode_responses=False)
        logger.info("Redis cache enabled: %s", url)
    except Exception as exc:  # pragma: no cover
        logger.warning("Redis unavailable, using in-memory cache: %s", exc)
        _redis_client = None
    return _redis_client


# ── RedisCache ────────────────────────────────────────────────────────────────

class RedisCache:
    """
    Cache backed by Redis (when REDIS_URL is set) with in-memory TTLCache fallback.

    Sync methods (get/set/delete/delete_prefix) always use the in-memory fallback —
    safe to call from non-async code.

    Async methods (aget/aset/adelete/adelete_prefix) prefer Redis; on error or when
    Redis is not configured they transparently fall back to in-memory.
    """

    def __init__(self, prefix: str, ttl: float, maxsize: int = 256) -> None:
        self._prefix = prefix
        self._ttl = int(ttl)
        self._fallback = TTLCache(maxsize=maxsize, ttl=int(ttl))

    # ── Key helpers ───────────────────────────────────────────────────────────

    def _rkey(self, key: str) -> str:
        return f"botgpt:{self._prefix}:{key}"

    # ── Sync interface (in-memory only) ───────────────────────────────────────

    def get(self, key: str) -> Any | None:
        return self._fallback.get(key)

    def set(self, key: str, value: Any) -> None:
        self._fallback.set(key, value)

    def delete(self, key: str) -> None:
        self._fallback.delete(key)

    def delete_prefix(self, prefix: str) -> None:
        self._fallback.delete_prefix(prefix)

    # ── Async interface (Redis + in-memory) ───────────────────────────────────

    async def aget(self, key: str) -> Any | None:
        r = _get_redis_client()
        if r is not None:
            try:
                raw = await r.get(self._rkey(key))
                if raw is not None:
                    return json.loads(raw)
                return None
            except Exception as exc:
                logger.debug("Redis aget error, falling back to memory: %s", exc)
        return self._fallback.get(key)

    async def aset(self, key: str, value: Any) -> None:
        self._fallback.set(key, value)
        r = _get_redis_client()
        if r is not None:
            try:
                await r.set(self._rkey(key), json.dumps(value), ex=self._ttl)
            except Exception as exc:
                logger.debug("Redis aset error: %s", exc)

    async def adelete(self, key: str) -> None:
        self._fallback.delete(key)
        r = _get_redis_client()
        if r is not None:
            try:
                await r.delete(self._rkey(key))
            except Exception as exc:
                logger.debug("Redis adelete error: %s", exc)

    async def adelete_prefix(self, prefix: str) -> None:
        self._fallback.delete_prefix(prefix)
        r = _get_redis_client()
        if r is not None:
            try:
                pattern = self._rkey(prefix) + "*"
                async for rkey in r.scan_iter(match=pattern):
                    await r.delete(rkey)
            except Exception as exc:
                logger.debug("Redis adelete_prefix error: %s", exc)


def _make_cache(prefix: str, ttl: float, maxsize: int = 256) -> RedisCache:
    """Return a RedisCache instance (falls back to in-memory when Redis unavailable)."""
    return RedisCache(prefix=prefix, ttl=ttl, maxsize=maxsize)


# ── Cache instances ────────────────────────────────────────────────────────────

# Widget appearance config: keyed by project_id string. TTL 5 min.
widget_config_cache = _make_cache("widget", ttl=300, maxsize=500)

# Embedding vectors: keyed by hash of question text. TTL 1 hour.
embedding_cache = _make_cache("emb", ttl=3600, maxsize=2000)

# Full RAG query responses: keyed by hash of (project_id + question). TTL 10 min.
query_cache = _make_cache("query", ttl=600, maxsize=1000)


# ── Helpers ────────────────────────────────────────────────────────────────────

def embedding_key(text: str) -> str:
    # Normalize: lowercase + collapse whitespace so "What is X?" and "what is x?" share a cache entry
    normalized = " ".join(text.lower().split())
    return "emb:" + hashlib.sha256(normalized.encode()).hexdigest()


def query_cache_key(
    project_id: str,
    question: str,
    *,
    history_messages: list[dict] | None = None,
    cfg_hash: str | None = None,
) -> str:
    """Cached RAG-answer key.

    Format: ``q:{project_id}:{sha256(question + last 2 user turns + cfg)}``.

    The project_id sits in the literal key (not just the hash) so callers can
    use ``adelete_prefix(f"q:{project_id}:")`` to invalidate one project's
    cache without nuking other projects (we call this from
    ``_embed_document_task`` when new docs land).

    History is folded in because the same question after different turns
    means different things ("yes, that one" depends entirely on context).
    Only the last 2 user messages are hashed — that's enough to disambiguate
    follow-ups without making the key too sticky to rehit. cfg_hash captures
    config that changes the answer style (strict_mode, language, etc.) so
    flipping it doesn't serve a stale answer.
    """
    parts: list[str] = [question.lower().strip()]

    if history_messages:
        recent_user = [
            (m.get("content") or "").strip().lower()
            for m in history_messages
            if m.get("role") == "user"
        ]
        # Hash up to the last 2 user turns into the key.
        for h in recent_user[-2:]:
            parts.append("U:" + h)

    if cfg_hash:
        parts.append("C:" + cfg_hash)

    qhash = hashlib.sha256("\n".join(parts).encode()).hexdigest()
    return f"q:{project_id}:{qhash}"


def cfg_hash_for_cache(cfg: dict | None) -> str:
    """Stable short hash of the cfg fields that change the answer.

    Only includes the fields whose change should invalidate the cache (style,
    strictness, language, role, custom instructions). Things like
    ``personality`` shifting tone phrasing wouldn't change the *facts*; we
    still include it because tone difference is user-visible.
    """
    if not cfg:
        return "0"
    keep = (
        "strict_mode", "language", "personality", "response_length",
        "use_emojis", "role", "custom_role_name", "role_description",
        "custom_instructions", "topics_to_avoid", "fallback_answer",
        "enable_actions",
    )
    snapshot = {k: cfg.get(k) for k in keep}
    return hashlib.sha256(
        json.dumps(snapshot, sort_keys=True, default=str).encode()
    ).hexdigest()[:16]
