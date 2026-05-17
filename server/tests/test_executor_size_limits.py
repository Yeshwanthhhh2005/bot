"""
Tests for executor.py size-limit guards:
  - 1 MB request body cap (static spec + post-substitution)
  - 256 KB streaming response abort ("response_too_large")
  - 16 KB LLM body truncation with marker
"""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from server.tools.executor import (
    _LLM_BODY_CAP,
    _REQUEST_BODY_CAP,
    _RESPONSE_BODY_CAP,
    _execute_http,
    _maybe_truncate_for_llm,
    _validate_tool_spec,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_stream_mock(chunks: list[bytes], status_code: int = 200, content_type: str = "text/plain"):
    """
    Build a minimal mock chain for httpx.AsyncClient used as:

        async with httpx.AsyncClient(...) as client:
            async with client.stream(method, url, ...) as resp:
                async for chunk in resp.aiter_bytes(): ...
    """
    async def _aiter():
        for chunk in chunks:
            yield chunk

    resp = MagicMock()
    resp.status_code = status_code
    resp.is_success = (200 <= status_code < 300)
    resp.headers = {"content-type": content_type}
    resp.aiter_bytes = _aiter

    stream_ctx = AsyncMock()
    stream_ctx.__aenter__ = AsyncMock(return_value=resp)
    stream_ctx.__aexit__ = AsyncMock(return_value=False)

    client = MagicMock()
    client.stream = MagicMock(return_value=stream_ctx)

    client_ctx = AsyncMock()
    client_ctx.__aenter__ = AsyncMock(return_value=client)
    client_ctx.__aexit__ = AsyncMock(return_value=False)

    return client_ctx


# ═══════════════════════════════════════════════════════════════════════════════
# 1. Request body cap
# ═══════════════════════════════════════════════════════════════════════════════

class TestRequestBodyCap:

    # ── Static spec (validate_tool_spec) ──────────────────────────────────────

    def test_static_body_under_limit_passes(self):
        spec = {"body_schema": {"key": "value"}}
        assert _validate_tool_spec(spec) == []

    def test_static_body_exactly_at_limit_passes(self):
        # Build a body_schema that serialises to exactly _REQUEST_BODY_CAP bytes.
        # json.dumps({"k": ""}) → '{"k": ""}' (9 bytes incl. space after colon).
        template_overhead = len(json.dumps({"k": ""}).encode())
        padding = "x" * (_REQUEST_BODY_CAP - template_overhead)
        spec = {"body_schema": {"k": padding}}
        serialised = json.dumps(spec["body_schema"]).encode()
        assert len(serialised) == _REQUEST_BODY_CAP
        assert _validate_tool_spec(spec) == []

    def test_static_body_over_limit_returns_error(self):
        # body_schema larger than 1 MB
        big_value = "x" * (_REQUEST_BODY_CAP + 1)
        spec = {"body_schema": {"data": big_value}}
        errors = _validate_tool_spec(spec)
        assert len(errors) == 1
        assert "exceeding" in errors[0]

    def test_no_body_schema_passes(self):
        assert _validate_tool_spec({"method": "GET", "url": "https://example.com"}) == []

    # ── Dynamic body (post-argument substitution in _execute_http) ────────────

    @pytest.mark.asyncio
    async def test_dynamic_body_over_limit_rejected_before_request(self):
        """A large argument value that pushes body > 1 MB must be rejected
        without any network call."""
        big_arg = "x" * (_REQUEST_BODY_CAP + 1)
        spec = {"method": "POST", "url": "https://example.com/api"}

        with patch("httpx.AsyncClient") as mock_cls:
            result = await _execute_http(spec, {"payload": big_arg})

        # No httpx client should have been constructed
        mock_cls.assert_not_called()
        assert result.status == "error"
        assert "exceeding" in result.error
        assert result.body is None

    @pytest.mark.asyncio
    async def test_dynamic_body_under_limit_proceeds(self):
        small_arg = "hello"
        spec = {"method": "POST", "url": "https://example.com/api"}
        chunk = b'{"ok": true}'

        with patch("httpx.AsyncClient", return_value=_make_stream_mock(
            [chunk], content_type="application/json"
        )):
            result = await _execute_http(spec, {"msg": small_arg})

        assert result.status == "ok"


# ═══════════════════════════════════════════════════════════════════════════════
# 2. Response body cap (streaming abort)
# ═══════════════════════════════════════════════════════════════════════════════

class TestResponseBodyCap:

    @pytest.mark.asyncio
    async def test_oversized_response_aborted(self):
        """A response body > 256 KB must produce status='error', error='response_too_large',
        and body=None (no partial data returned to the LLM)."""
        big_chunk = b"x" * (_RESPONSE_BODY_CAP + 1)
        spec = {"method": "GET", "url": "https://example.com/data"}

        with patch("httpx.AsyncClient", return_value=_make_stream_mock([big_chunk])):
            result = await _execute_http(spec, {})

        assert result.status == "error"
        assert "larger than" in (result.error or "") or "256 KB" in (result.error or "")
        assert result.body is None

    @pytest.mark.asyncio
    async def test_oversized_response_across_multiple_chunks(self):
        """Overflow detected mid-stream when cumulative bytes cross the cap."""
        # Two chunks that are fine individually but overflow together
        half = _RESPONSE_BODY_CAP // 2 + 1
        chunks = [b"x" * half, b"y" * half]
        spec = {"method": "GET", "url": "https://example.com/data"}

        with patch("httpx.AsyncClient", return_value=_make_stream_mock(chunks)):
            result = await _execute_http(spec, {})

        assert result.status == "error"
        assert "larger than" in (result.error or "") or "256 KB" in (result.error or "")
        assert result.body is None

    @pytest.mark.asyncio
    async def test_response_at_cap_passes(self):
        """A response of exactly _RESPONSE_BODY_CAP bytes is allowed."""
        exact_chunk = b"x" * _RESPONSE_BODY_CAP
        spec = {"method": "GET", "url": "https://example.com/data"}

        with patch("httpx.AsyncClient", return_value=_make_stream_mock(
            [exact_chunk], content_type="text/plain"
        )):
            result = await _execute_http(spec, {})

        assert result.status == "ok"
        assert result.body is not None

    @pytest.mark.asyncio
    async def test_small_response_returns_body(self):
        payload = {"result": "ok", "count": 42}
        chunk = json.dumps(payload).encode()
        spec = {"method": "GET", "url": "https://example.com/api"}

        with patch("httpx.AsyncClient", return_value=_make_stream_mock(
            [chunk], content_type="application/json"
        )):
            result = await _execute_http(spec, {})

        assert result.status == "ok"
        assert result.body == payload


# ═══════════════════════════════════════════════════════════════════════════════
# 3. LLM body truncation at 16 KB
# ═══════════════════════════════════════════════════════════════════════════════

class TestLlmTruncation:

    # ── Unit tests for _maybe_truncate_for_llm ────────────────────────────────

    def test_small_dict_returned_unchanged(self):
        body = {"key": "value"}
        assert _maybe_truncate_for_llm(body) is body

    def test_small_string_returned_unchanged(self):
        body = "hello world"
        assert _maybe_truncate_for_llm(body) == body

    def test_oversized_dict_truncated_to_string_with_marker(self):
        big_body = {"data": "x" * (_LLM_BODY_CAP + 1000)}
        result = _maybe_truncate_for_llm(big_body)
        assert isinstance(result, str)
        assert "... [truncated:" in result
        assert "more bytes]" in result

    def test_oversized_string_truncated_with_marker(self):
        big_str = "a" * (_LLM_BODY_CAP + 500)
        result = _maybe_truncate_for_llm(big_str)
        assert isinstance(result, str)
        assert "... [truncated:" in result
        assert len(result.encode("utf-8")) > _LLM_BODY_CAP  # marker pushes past cap, but data portion is capped

    def test_truncated_marker_reports_correct_overflow(self):
        # Build a string 1 byte over the cap
        base = "a" * _LLM_BODY_CAP
        extra = "z"
        body = base + extra
        result = _maybe_truncate_for_llm(body)
        # overflow should be exactly len(extra) byte = 1
        assert "... [truncated: 1 more bytes]" in result

    def test_exactly_at_cap_not_truncated(self):
        body = "x" * _LLM_BODY_CAP
        result = _maybe_truncate_for_llm(body)
        assert result == body
        assert "truncated" not in str(result)

    def test_non_string_non_collection_passthrough(self):
        assert _maybe_truncate_for_llm(42) == 42
        assert _maybe_truncate_for_llm(None) is None

    # ── Integration: truncation marker visible in _execute_http result ─────────

    @pytest.mark.asyncio
    async def test_large_json_response_truncated_with_marker(self):
        """A JSON response > 16 KB must appear truncated in result.body."""
        big_payload = {"items": ["x" * 100] * 200}   # well over 16 KB serialised
        chunk = json.dumps(big_payload).encode()
        assert len(chunk) > _LLM_BODY_CAP, "test data must exceed the cap"

        spec = {"method": "GET", "url": "https://example.com/api"}

        with patch("httpx.AsyncClient", return_value=_make_stream_mock(
            [chunk], content_type="application/json"
        )):
            result = await _execute_http(spec, {})

        assert result.status == "ok"
        assert isinstance(result.body, str)
        assert "... [truncated:" in result.body
        assert "more bytes]" in result.body

    @pytest.mark.asyncio
    async def test_small_json_response_not_truncated(self):
        payload = {"status": "ok"}
        chunk = json.dumps(payload).encode()

        spec = {"method": "GET", "url": "https://example.com/api"}

        with patch("httpx.AsyncClient", return_value=_make_stream_mock(
            [chunk], content_type="application/json"
        )):
            result = await _execute_http(spec, {})

        assert result.body == payload  # dict preserved, no truncation
