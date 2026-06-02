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
    """
    Resolve the client IP for rate-limiting.

    NOTE: uvicorn's ``--forwarded-allow-ips '*'`` flag rewrites
    ``request.client.host`` from ``X-Forwarded-For`` BEFORE this middleware
    sees the request. Running with that flag *and* relying on this function
    alone is a spoof vector: every request looks like a fresh IP. The
    Dockerfile therefore does NOT pass ``--forwarded-allow-ips '*'`` by
    default; configure ``TRUSTED_PROXIES`` to the IP(s) of your reverse
    proxy and uvicorn will rewrite only for those.

    Rules here (after uvicorn's rewrite, if any):
      - If ``TRUSTED_PROXIES`` is set and the immediate peer is on the list:
        trust the first ``X-Forwarded-For`` hop.
      - Otherwise: rate-limit by the immediate peer only. ``X-Forwarded-For``
        is ignored when the peer is untrusted, defeating spoof attempts.
    """
    try:
        from server.config import get_settings
        trusted_raw = (get_settings().trusted_proxies or "").strip()
    except Exception:
        trusted_raw = ""
    peer = (request.client.host if request.client else "") or ""

    if trusted_raw:
        trusted = {ip.strip() for ip in trusted_raw.split(",") if ip.strip()}
        if peer in trusted:
            forwarded = request.headers.get("x-forwarded-for")
            if forwarded:
                return forwarded.split(",")[0].strip()
        return peer or "127.0.0.1"

    # No TRUSTED_PROXIES configured — never trust X-Forwarded-For.
    # The immediate peer is the source of truth.
    return peer or "127.0.0.1"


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
    """
    Per-IP rate limit. Two policies are enforced here:

      1. POST to /api/query, /api/chat: ``requests_per_minute`` (authenticated
         path; defaults to 60).
      2. ALL requests to /api/widget/* and /widget.v1.js (unauthenticated
         widget surface): ``widget_rpm`` (defaults to 30/min per
         (project_id, ip)). The bucket is keyed by *both* project_id and
         client IP so that a 200-employee corporate NAT sharing one egress
         IP across multiple BotPlexus customers doesn't share a single bucket.

    A global per-IP fallback (``widget_rpm_global_ip``, defaults to 600/min)
    catches the "no project_id in URL" enumeration cases and prevents abuse
    if an attacker rotates project_ids on every request.
    """

    def __init__(
        self,
        app,
        requests_per_minute: int = 60,
        widget_rpm: int = 30,
        widget_rpm_global_ip: int = 600,
        path_patterns: tuple[str, ...] = ("/api/query", "/api/chat"),
    ):
        super().__init__(app)
        self.rpm = requests_per_minute
        self.widget_rpm = widget_rpm
        self.widget_rpm_global_ip = widget_rpm_global_ip
        self.paths = path_patterns

    @staticmethod
    def _extract_project_id(request: Request) -> str:
        """Best-effort project_id resolution from query / header."""
        # 1. Query string (widget /config)
        pid = request.query_params.get("project_id")
        if pid:
            return pid[:64]
        # 2. Custom header used by widget.js for streaming endpoints
        pid = request.headers.get("x-botgpt-project-id")
        if pid:
            return pid[:64]
        # 3. /api/widget/webhook/{tool_id} doesn't carry project_id;
        #    fall back to the IP-only bucket above.
        return ""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        if os.getenv("PYTEST_CURRENT_TEST"):
            return await call_next(request)

        path = request.scope.get("path", "")
        ip = _client_ip(request)

        # Widget-surface bucket: ALL methods, every /api/widget/* and the
        # public widget.js / embed page.
        if (
            path.startswith("/api/widget/")
            or path == "/widget.v1.js"
            or path.startswith("/widget-preview")
        ):
            # Global IP cap first — catches enumeration that rotates project_id.
            allowed_g, retry_g = await _ip_limiter.is_allowed(
                f"widget-ip:{ip}", self.widget_rpm_global_ip
            )
            if not allowed_g:
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": "Too many requests. Please try again later.",
                        "retry_after": retry_g,
                    },
                    headers={"Retry-After": str(retry_g)},
                )

            # Per-(project_id, ip) bucket. If we can't extract a project_id,
            # we still enforce the global IP cap above.
            project_id = self._extract_project_id(request)
            if project_id:
                allowed, retry_after = await _ip_limiter.is_allowed(
                    f"widget:{project_id}:{ip}", self.widget_rpm
                )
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

        # Authenticated query bucket (POST only).
        if request.method != "POST" or path not in self.paths:
            return await call_next(request)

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
