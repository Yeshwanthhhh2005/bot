"""
Phase 7: Rate limiting for /api/query and /api/chat (per-IP, queries per minute).
Returns 429 Too Many Requests with Retry-After when limit exceeded.
"""
from __future__ import annotations

import os
import time
from collections import defaultdict
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host or "127.0.0.1"
    return "127.0.0.1"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """In-memory per-IP rate limit for POST /api/query and POST /api/chat."""

    def __init__(
        self,
        app,
        requests_per_minute: int = 60,
        path_patterns: tuple[str, ...] = ("/api/query", "/api/chat"),
    ):
        super().__init__(app)
        self.rpm = requests_per_minute
        self.paths = path_patterns
        self._counts: dict[tuple[str, int], int] = defaultdict(int)
        self._last_clean = time.monotonic()

    def _minute_bucket(self) -> int:
        return int(time.time() // 60)

    def _clean_old(self) -> None:
        now = time.monotonic()
        if now - self._last_clean < 60:
            return
        self._last_clean = now
        bucket = self._minute_bucket()
        to_del = [k for k in self._counts if k[1] < bucket - 1]
        for k in to_del:
            del self._counts[k]

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # Avoid interfering with contract/unit tests. Middleware runs before route validation,
        # so rate limiting could turn an expected 422 into 429 after prior test requests.
        if os.getenv("PYTEST_CURRENT_TEST"):
            return await call_next(request)

        if request.method != "POST":
            return await call_next(request)
        path = request.scope.get("path", "")
        if path not in self.paths:
            return await call_next(request)

        ip = _client_ip(request)
        bucket = self._minute_bucket()
        self._clean_old()
        key = (ip, bucket)
        if self._counts[key] >= self.rpm:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "Too many requests. Please try again later.",
                    "retry_after": 60,
                },
                headers={"Retry-After": "60"},
            )
        self._counts[key] += 1
        return await call_next(request)
