"""
Phase 7: Structured request logging — method, path, status_code, duration_ms.
Correlation ID per request for observability; logs in parseable format for central logging.
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from server.metrics import REQUEST_COUNT, REQUEST_LATENCY, QUERY_COUNT, QUERY_LATENCY, HTTP_ERRORS, _path_label

logger = logging.getLogger(__name__)

# Header to expose correlation ID to clients (for support/debugging)
CORRELATION_HEADER = "X-Request-Id"


class LoggingMiddleware(BaseHTTPMiddleware):
    """Log every request with correlation ID; record Prometheus metrics."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        correlation_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        request.state.correlation_id = correlation_id

        method = request.method
        path = request.scope.get("path", "")
        path_label = _path_label(path)
        t0 = time.monotonic()
        response = await call_next(request)
        duration_s = time.monotonic() - t0
        status = getattr(response, "status_code", 0)

        REQUEST_COUNT.labels(method=method, path=path_label).inc()
        REQUEST_LATENCY.labels(method=method, path=path_label).observe(duration_s)
        if status >= 500:
            HTTP_ERRORS.labels(status_class="5xx").inc()

        if path in ("/api/query", "/api/chat"):
            QUERY_COUNT.inc()
            QUERY_LATENCY.observe(duration_s)

        # Structured log with correlation_id for tracing (e.g. Grafana Loki, CloudWatch)
        logger.info(
            "request request_id=%s method=%s path=%s status=%s duration_ms=%.0f",
            correlation_id,
            method,
            path_label,
            status,
            duration_s * 1000,
        )
        # Expose correlation ID so clients can reference it in support requests
        if hasattr(response, "headers") and response.headers is not None:
            response.headers[CORRELATION_HEADER] = correlation_id
        return response
