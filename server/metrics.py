"""
Phase 7: Prometheus metrics — request count, error count, request duration.
Expose via GET /metrics for scraping.
"""
from __future__ import annotations

from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

# Request total by method and path (labels sanitized to avoid cardinality explosion)
REQUEST_COUNT = Counter(
    "botgpt_http_requests_total",
    "Total HTTP requests",
    ["method", "path"],
)

# Request duration in seconds
REQUEST_LATENCY = Histogram(
    "botgpt_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

# Query (RAG) specific: count and latency (for /api/query and /api/chat)
QUERY_COUNT = Counter("botgpt_query_requests_total", "Total RAG query requests")
QUERY_LATENCY = Histogram(
    "botgpt_query_duration_seconds",
    "RAG query latency in seconds",
    buckets=(0.1, 0.5, 1.0, 2.0, 5.0, 10.0),
)


def _path_label(path: str) -> str:
    """Reduce cardinality: use path as-is for known API paths, else 'other'."""
    if path in ("/api/query", "/api/chat", "/api/documents", "/api/analytics/queries", "/api/analytics/performance"):
        return path
    if path.startswith("/api/"):
        return "/api/*"
    return "other"


def get_metrics() -> tuple[bytes, str]:
    """Return (body, content_type) for GET /metrics."""
    return generate_latest(), CONTENT_TYPE_LATEST
