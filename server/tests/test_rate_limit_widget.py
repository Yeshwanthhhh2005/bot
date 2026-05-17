"""
Tests for the per-(project_id, ip) widget bucket added in the hardening sprint.

The middleware enforces two independent buckets on the widget surface:
  1. Global per-IP cap (widget_rpm_global_ip, default 600/min) — defeats
     enumeration that rotates project_id from a single IP.
  2. Per-(project_id, ip) cap (widget_rpm, default 30/min) — keeps a noisy
     corporate NAT from starving other tenants' widgets.

Tests target the helper methods directly so they don't depend on the
production middleware chain.
"""
from __future__ import annotations

import pytest
from unittest.mock import MagicMock

from server.middleware.rate_limit import (
    RateLimitMiddleware,
    SlidingWindowLimiter,
    _client_ip,
)


# ── project_id extraction ─────────────────────────────────────────────────────


class _FakeRequest:
    def __init__(self, query_params=None, headers=None, client_host="1.2.3.4", scope=None):
        # Starlette-shaped enough for the methods we call.
        self.query_params = query_params or {}
        self.headers = headers or {}
        client = MagicMock()
        client.host = client_host
        self.client = client
        self.scope = scope or {"path": "/api/widget/query"}


def _new_extract(req):
    """The middleware method is bound on the class; call it as a static."""
    return RateLimitMiddleware._extract_project_id(req)


def test_extract_project_id_from_query_param():
    req = _FakeRequest(query_params={"project_id": "abc-123"})
    assert _new_extract(req) == "abc-123"


def test_extract_project_id_from_header():
    req = _FakeRequest(headers={"x-botgpt-project-id": "header-pid"})
    assert _new_extract(req) == "header-pid"


def test_extract_project_id_query_wins_over_header():
    req = _FakeRequest(
        query_params={"project_id": "from-query"},
        headers={"x-botgpt-project-id": "from-header"},
    )
    assert _new_extract(req) == "from-query"


def test_extract_project_id_truncated_to_64():
    req = _FakeRequest(query_params={"project_id": "a" * 1000})
    assert len(_new_extract(req)) == 64


def test_extract_project_id_missing_returns_empty():
    req = _FakeRequest()
    assert _new_extract(req) == ""


# ── Client-IP resolution ──────────────────────────────────────────────────────


def test_client_ip_uses_peer_when_no_trusted_proxies(monkeypatch):
    """X-Forwarded-For is IGNORED when TRUSTED_PROXIES isn't set."""
    monkeypatch.setattr("server.config.get_settings", lambda: type("S", (), {"trusted_proxies": ""})())
    req = _FakeRequest(
        headers={"x-forwarded-for": "9.9.9.9"},
        client_host="1.2.3.4",
    )
    assert _client_ip(req) == "1.2.3.4"


def test_client_ip_honors_xff_only_for_trusted_proxy(monkeypatch):
    """When the immediate peer IS the trusted proxy, XFF is trusted."""
    monkeypatch.setattr("server.config.get_settings", lambda: type("S", (), {"trusted_proxies": "10.0.0.1"})())
    req = _FakeRequest(
        headers={"x-forwarded-for": "9.9.9.9, 10.0.0.1"},
        client_host="10.0.0.1",
    )
    assert _client_ip(req) == "9.9.9.9"


def test_client_ip_rejects_xff_from_untrusted_peer(monkeypatch):
    """An untrusted peer can't spoof an IP via XFF."""
    monkeypatch.setattr("server.config.get_settings", lambda: type("S", (), {"trusted_proxies": "10.0.0.1"})())
    req = _FakeRequest(
        headers={"x-forwarded-for": "9.9.9.9"},
        client_host="8.8.8.8",
    )
    assert _client_ip(req) == "8.8.8.8"


# ── SlidingWindowLimiter behaviour ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_limiter_admits_until_cap_then_blocks():
    """The in-memory fallback should admit N then refuse with retry_after."""
    limiter = SlidingWindowLimiter(window_secs=60, key_prefix="rl:test-a")
    for i in range(5):
        allowed, _ = await limiter.is_allowed("user-1", limit=5)
        assert allowed, f"request {i+1} should be admitted"
    allowed, retry = await limiter.is_allowed("user-1", limit=5)
    assert not allowed
    # retry_after is computed as (oldest_ts + window - now) + 1, so right
    # after admit-burst the lower bound is ~window seconds. Allow 1s slack.
    assert 1 <= retry <= 62


@pytest.mark.asyncio
async def test_limiter_separates_identifiers():
    """Two different keys keep independent windows."""
    limiter = SlidingWindowLimiter(window_secs=60, key_prefix="rl:test-b")
    for _ in range(3):
        ok, _ = await limiter.is_allowed("alice", limit=3)
        assert ok
    # alice exhausted, bob fresh
    ok, _ = await limiter.is_allowed("alice", limit=3)
    assert not ok
    ok, _ = await limiter.is_allowed("bob", limit=3)
    assert ok


@pytest.mark.asyncio
async def test_widget_bucket_keying_keeps_projects_isolated():
    """Two different projects from the same IP do NOT share a bucket."""
    limiter = SlidingWindowLimiter(window_secs=60, key_prefix="rl:ip")
    ip = "203.0.113.7"
    # Project A: spend all 3 of its budget
    for _ in range(3):
        ok, _ = await limiter.is_allowed(f"widget:projA:{ip}", limit=3)
        assert ok
    ok, _ = await limiter.is_allowed(f"widget:projA:{ip}", limit=3)
    assert not ok
    # Project B from the same IP should NOT be affected
    ok, _ = await limiter.is_allowed(f"widget:projB:{ip}", limit=3)
    assert ok
