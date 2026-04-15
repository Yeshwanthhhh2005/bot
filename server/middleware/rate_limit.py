"""
Rate limiting for /api/query, /api/chat (per-IP, queries per minute).
Returns 429 Too Many Requests with Retry-After when limit exceeded.

Uses Redis sorted sets (sliding window) when REDIS_URL is configured;
falls back to in-memory when Redis is unavailable or not configured.
"""
from __future__ import annotations

import logging
import os
import time
import uuid
from collections import defaultdict
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

logger = logging.getLogger(__name__)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host or "127.0.0.1"
    return "127.0.0.1"


class SlidingWindowLimiter:
    """
    Per-key sliding-window rate limiter backed by Redis sorted sets.
    Falls back to in-memory when Redis is unavailable or not configured.

    Redis key schema: botgpt:{prefix}:{identifier}
    Each member is a uuid4 hex string; score is Unix timestamp (float).
    """

    def __init__(self, window_secs: int = 60, key_prefix: str = "rl") -> None:
        self._window = window_secs
        self._prefix = key_prefix
        # In-memory fallback state
        self._mem_windows: dict[str, list[float]] = defaultdict(list)
        self._mem_last_clean: float = 0.0

    def _rkey(self, identifier: str) -> str:
        return f"botgpt:{self._prefix}:{identifier}"

    async def is_allowed(self, identifier: str, limit: int) -> tuple[bool, int]:
        """
        Check whether identifier is within the rate limit.
        Returns (allowed, retry_after_seconds).
        """
        from server.cache import _get_redis_client

        redis_client = _get_redis_client()
        if redis_client is not None:
            try:
                return await self._redis_check(redis_client, identifier, limit)
            except Exception as exc:
                logger.warning(
                    "Redis rate-limit error, falling back to in-memory: %s", exc
                )
        return self._memory_check(identifier, limit)

    async def _redis_check(
        self, redis_client, identifier: str, limit: int
    ) -> tuple[bool, int]:
        now = time.time()
        cutoff = now - self._window
        key = self._rkey(identifier)

        # Remove stale entries and read current window count atomically
        pipe = redis_client.pipeline(transaction=False)
        pipe.zremrangebyscore(key, "-inf", cutoff)
        pipe.zcard(key)
        results = await pipe.execute()
        count: int = results[1]

        if count >= limit:
            # Use the oldest surviving entry to compute a precise Retry-After
            oldest = await redis_client.zrange(key, 0, 0, withscores=True)
            if oldest:
                oldest_ts = float(oldest[0][1])
                retry_after = max(1, int(oldest_ts + self._window - now) + 1)
            else:
                retry_after = self._window
            return False, retry_after

        # Admit the request: add a uniquely-keyed member and refresh TTL
        member = uuid.uuid4().hex
        pipe2 = redis_client.pipeline(transaction=False)
        pipe2.zadd(key, {member: now})
        pipe2.expire(key, self._window)
        await pipe2.execute()
        return True, 0

    def _memory_check(self, identifier: str, limit: int) -> tuple[bool, int]:
        now = time.time()
        cutoff = now - self._window
        # Evict expired timestamps for this key
        self._mem_windows[identifier] = [
            t for t in self._mem_windows[identifier] if t > cutoff
        ]
        window = self._mem_windows[identifier]

        if len(window) >= limit:
            oldest = min(window)
            retry_after = max(1, int(oldest + self._window - now) + 1)
            return False, retry_after

        window.append(now)
        self._mem_clean()
        return True, 0

    def _mem_clean(self) -> None:
        """Periodically evict empty / fully-expired keys from the in-memory store."""
        now = time.time()
        if now - self._mem_last_clean < 120:
            return
        self._mem_last_clean = now
        cutoff = now - self._window
        stale = [k for k, v in self._mem_windows.items() if not v or max(v) < cutoff]
        for k in stale:
            del self._mem_windows[k]


# Shared limiter instances — imported by auth.py (_api_key_limiter)
# and widget_public.py (_ip_limiter).
_ip_limiter = SlidingWindowLimiter(window_secs=60, key_prefix="rl:ip")
_api_key_limiter = SlidingWindowLimiter(window_secs=60, key_prefix="rl:key")


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-IP rate limit for POST /api/query and POST /api/chat.
    Uses Redis sorted sets (sliding window) with in-memory fallback.
    """

    def __init__(
        self,
        app,
        requests_per_minute: int = 60,
        path_patterns: tuple[str, ...] = ("/api/query", "/api/chat"),
    ):
        super().__init__(app)
        self.rpm = requests_per_minute
        self.paths = path_patterns

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # Skip during unit/integration tests to avoid corrupting expected status codes.
        if os.getenv("PYTEST_CURRENT_TEST"):
            return await call_next(request)

        if request.method != "POST":
            return await call_next(request)
        path = request.scope.get("path", "")
        if path not in self.paths:
            return await call_next(request)

        ip = _client_ip(request)
        allowed, retry_after = await _ip_limiter.is_allowed(ip, self.rpm)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "Too many requests. Please try again later.",
                    "retry_after": retry_after,
                },
                headers={"Retry-After": str(retry_after)},
            )
        return await call_next(request)
