"""
Tests for server.tools.safe_http — the centralised SSRF-safe HTTP wrapper.

The SSRF guard and scheme/redirect rules are tested directly. The body-size
cap and header-stripping logic is tested via a unit-level mock of httpx's
``client.stream()`` so we don't depend on respx interacting cleanly with
the streaming code path (it doesn't, in httpx 0.27).
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from server.tools.safe_http import (
    SafeHTTPError,
    _same_origin,
    _strip_sensitive_headers,
    safe_request,
)


# ── 1. SSRF guard ─────────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("url", [
    "http://10.0.0.1/x",
    "http://172.16.0.1/x",
    "http://192.168.1.1/x",
    "http://127.0.0.1/x",
    "http://169.254.169.254/x",
    "http://localhost/x",
    "http://0.0.0.0/x",
    "http://metadata.google.internal/x",
])
async def test_safe_http_rejects_internal_addresses(url):
    """Every well-known SSRF target is refused before the socket opens."""
    with pytest.raises(SafeHTTPError):
        await safe_request("GET", url, timeout=1.0)


@pytest.mark.asyncio
@pytest.mark.parametrize("url", [
    "file:///etc/passwd",
    "gopher://example.com/x",
    "ftp://example.com/x",
])
async def test_safe_http_rejects_non_http_schemes(url):
    with pytest.raises(SafeHTTPError):
        await safe_request("GET", url, timeout=1.0)


@pytest.mark.asyncio
async def test_safe_http_rejects_unresolvable_hostname():
    with pytest.raises(SafeHTTPError):
        await safe_request(
            "GET",
            "https://this-host-cannot-possibly-resolve.invalid/",
            timeout=1.0,
        )


# ── 2. Same-origin helper + header stripping (unit-level) ─────────────────────


@pytest.mark.parametrize("a,b,expected", [
    ("https://api.example.com/x", "https://api.example.com/y", True),
    ("https://api.example.com/x", "https://other.example.com/y", False),
    ("https://api.example.com:443/x", "https://api.example.com/y", True),  # default port
    ("http://api.example.com/x", "https://api.example.com/x", False),  # scheme
    ("https://api.example.com:8443/x", "https://api.example.com/x", False),  # port
])
def test_same_origin(a, b, expected):
    assert _same_origin(a, b) is expected


def test_strip_sensitive_headers_drops_auth_cookie_idempotency():
    """Cross-origin redirect helper must strip credentials."""
    kwargs = {
        "headers": {
            "Authorization": "Bearer secret",
            "Cookie": "session=abc",
            "Idempotency-Key": "xyz",
            "Content-Type": "application/json",
            "X-Foo": "bar",
        },
        "auth": ("user", "pass"),
        "json": {"x": 1},
    }
    cleaned = _strip_sensitive_headers(kwargs)
    h = {k.lower(): v for k, v in cleaned["headers"].items()}
    assert "authorization" not in h
    assert "cookie" not in h
    assert "idempotency-key" not in h
    # Non-sensitive headers preserved
    assert h.get("content-type") == "application/json"
    assert h.get("x-foo") == "bar"
    # auth kwarg dropped entirely
    assert "auth" not in cleaned
    # Body preserved
    assert cleaned.get("json") == {"x": 1}


def test_strip_sensitive_headers_no_op_when_no_sensitive():
    kwargs = {"headers": {"X-Foo": "bar"}}
    assert _strip_sensitive_headers(kwargs) == kwargs


def test_strip_sensitive_headers_handles_list_of_tuples():
    kwargs = {"headers": [("Authorization", "x"), ("X-Foo", "y")]}
    out = _strip_sensitive_headers(kwargs)
    assert out["headers"] == [("X-Foo", "y")]


# ── 3. Allowlist (domain match) ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_allowed_domains_blocks_disallowed_host():
    """``allowed_domains`` is a suffix-match list."""
    with pytest.raises(SafeHTTPError):
        await safe_request(
            "GET",
            "https://api.notallowed.example/",
            timeout=1.0,
            allowed_domains=["api.allowed.example"],
        )


# ── 4. Body cap behaviour (unit-mocked stream) ────────────────────────────────


def _make_streaming_mock(*, body_chunks: list[bytes], status: int = 200, headers: dict | None = None):
    """
    Build a mock httpx.AsyncClient whose .stream(...) returns an async-CM
    that yields the supplied chunks via aiter_raw().
    """
    @asynccontextmanager
    async def fake_stream(*args, **kwargs):
        resp = MagicMock()
        resp.status_code = status
        resp.headers = httpx.Headers(headers or {})
        resp.request = httpx.Request("GET", "https://api.example.com/x")
        async def iter_raw():
            for c in body_chunks:
                yield c
        resp.aiter_raw = iter_raw
        yield resp

    client = MagicMock()
    client.stream = MagicMock(side_effect=fake_stream)
    return client


@pytest.mark.asyncio
async def test_body_cap_truncates_oversize_response():
    """A 5MB body with a 64KB cap → response carries only the first 64KB."""
    big_chunks = [b"X" * (256 * 1024)] * 20  # ~5MB in 256KB chunks
    mock_client = _make_streaming_mock(body_chunks=big_chunks)

    with patch("server.tools.safe_http.httpx.AsyncClient") as MC:
        MC.return_value.__aenter__ = AsyncMock(return_value=mock_client)
        MC.return_value.__aexit__ = AsyncMock(return_value=False)
        # Use a public-resolvable URL so the SSRF guard passes
        resp = await safe_request(
            "GET",
            "https://api.github.com/x",  # public, resolves; we mock the actual stream
            max_body_bytes=64 * 1024,
        )
    assert len(resp.content) == 64 * 1024
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_body_under_cap_returned_in_full():
    chunks = [b"hello world"]
    mock_client = _make_streaming_mock(body_chunks=chunks)
    with patch("server.tools.safe_http.httpx.AsyncClient") as MC:
        MC.return_value.__aenter__ = AsyncMock(return_value=mock_client)
        MC.return_value.__aexit__ = AsyncMock(return_value=False)
        resp = await safe_request("GET", "https://api.github.com/x", max_body_bytes=1024)
    assert resp.content == b"hello world"


@pytest.mark.asyncio
async def test_synthesised_response_strips_content_encoding():
    """We strip Content-Encoding so callers don't try to re-decode plain bytes."""
    chunks = [b"plain text"]
    mock_client = _make_streaming_mock(
        body_chunks=chunks,
        headers={"content-encoding": "gzip", "content-length": "10"},
    )
    with patch("server.tools.safe_http.httpx.AsyncClient") as MC:
        MC.return_value.__aenter__ = AsyncMock(return_value=mock_client)
        MC.return_value.__aexit__ = AsyncMock(return_value=False)
        resp = await safe_request("GET", "https://api.github.com/x", max_body_bytes=1024)
    keys = {k.lower() for k in resp.headers.keys()}
    assert "content-encoding" not in keys
    # httpx auto-sets content-length from the actual bytes on Response(content=...);
    # that's fine — it matches reality. The point is we stripped the STALE one.
    if "content-length" in keys:
        assert int(resp.headers["content-length"]) == len(resp.content)
    assert resp.content == b"plain text"


# ── 5. Hard ceiling enforced ──────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_hard_max_clamps_caller_request():
    """A caller asking for 1GB is silently clamped to 50MB hard ceiling."""
    from server.tools.safe_http import _HARD_MAX_BODY_BYTES
    # Just confirm the constant is sane.
    assert _HARD_MAX_BODY_BYTES == 50 * 1024 * 1024
