"""
Phase 7: Structured request logging — method, path, status_code, duration_ms.
Logs after each request in a parseable format for central logging.
"""
from __future__ import annotations

import logging
import time
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from server.metrics import REQUEST_COUNT, REQUEST_LATENCY, QUERY_COUNT, QUERY_LATENCY, _path_label

logger = logging.getLogger(__name__)


class LoggingMiddleware(BaseHTTPMiddleware):
    """Log every request; record Prometheus metrics."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        method = request.method
        path = request.scope.get("path", "")
        path_label = _path_label(path)
        t0 = time.monotonic()
        response = await call_next(request)
        duration_s = time.monotonic() - t0
        status = getattr(response, "status_code", 0)

        REQUEST_COUNT.labels(method=method, path=path_label).inc()
        REQUEST_LATENCY.labels(method=method, path=path_label).observe(duration_s)

        if path in ("/api/query", "/api/chat"):
            QUERY_COUNT.inc()
            QUERY_LATENCY.observe(duration_s)

        # Structured log: key=value for easy parsing (e.g. by Grafana Loki, CloudWatch)
        logger.info(
            "request method=%s path=%s status=%s duration_ms=%.0f",
            method,
            path_label,
            status,
            duration_s * 1000,
        )
        return response
