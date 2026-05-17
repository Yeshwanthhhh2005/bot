"""
Tests for server/tools/circuit_breaker.py and the circuit-breaker + timeout
wiring in server/tools/executor.py.

Coverage:
  circuit_breaker:
    - stays CLOSED with no failures
    - stays CLOSED below the failure threshold
    - opens after >= 5 failures in the 60-second window
    - old failures (outside window) are NOT counted toward the threshold
    - OPEN circuit blocks immediately (is_open returns True)
    - half-open: one probe allowed after reset period
    - half-open probe success → CLOSED
    - half-open probe failure → OPEN again
    - only one probe let through while half-open
    - reset() force-closes
  executor:
    - per-tool timeout passed to httpx
    - OPEN circuit returns ToolResult(error="circuit_open") without HTTP call
"""
from __future__ import annotations

import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import server.tools.circuit_breaker as cb
from server.tools.circuit_breaker import (
    get_state,
    is_open,
    record,
    reset,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

_PID = "proj-1"
_TID = "tool-1"


def _fresh(pid=_PID, tid=_TID):
    """Reset breaker state and return (pid, tid) for convenience."""
    reset(pid, tid)
    return pid, tid


def _fail(n: int, pid=_PID, tid=_TID, *, age_s: float = 0.0) -> None:
    """Record *n* failures, optionally back-dated by *age_s* seconds."""
    state = cb._get(pid, tid)
    now = time.monotonic() - age_s
    for _ in range(n):
        state.history.append(cb._Execution(ts=now, ok=False))


def _succeed(n: int, pid=_PID, tid=_TID) -> None:
    for _ in range(n):
        record(pid, tid, success=True)


# ═══════════════════════════════════════════════════════════════════════════════
# 1. Circuit-breaker state machine
# ═══════════════════════════════════════════════════════════════════════════════

class TestCircuitBreakerStates:
    def setup_method(self):
        _fresh()

    def test_starts_closed(self):
        assert get_state(_PID, _TID) == "closed"

    def test_stays_closed_below_threshold(self):
        for _ in range(cb._FAILURE_THRESHOLD - 1):
            record(_PID, _TID, success=False)
        assert get_state(_PID, _TID) == "closed"

    def test_opens_at_threshold(self):
        for _ in range(cb._FAILURE_THRESHOLD):
            record(_PID, _TID, success=False)
        assert get_state(_PID, _TID) == "open"

    def test_old_failures_outside_window_not_counted(self):
        # Plant failures older than the window — should not trip the breaker
        _fail(cb._FAILURE_THRESHOLD, age_s=cb._WINDOW_SECS + 1)
        # One fresh failure — still below threshold for the window
        record(_PID, _TID, success=False)
        assert get_state(_PID, _TID) == "closed"

    def test_open_blocks_is_open(self):
        for _ in range(cb._FAILURE_THRESHOLD):
            record(_PID, _TID, success=False)
        assert is_open(_PID, _TID) is True

    def test_closed_allows_is_open(self):
        assert is_open(_PID, _TID) is False

    def test_transitions_to_half_open_after_reset_period(self):
        state = cb._get(_PID, _TID)
        state.opened_at = time.monotonic() - (cb._RESET_SECS + 1)
        assert get_state(_PID, _TID) == "half_open"

    def test_half_open_allows_one_probe(self):
        state = cb._get(_PID, _TID)
        state.opened_at = time.monotonic() - (cb._RESET_SECS + 1)
        assert is_open(_PID, _TID) is False   # probe let through
        assert is_open(_PID, _TID) is True    # second call blocked

    def test_half_open_probe_success_closes_circuit(self):
        state = cb._get(_PID, _TID)
        state.opened_at = time.monotonic() - (cb._RESET_SECS + 1)
        is_open(_PID, _TID)  # consume the probe slot
        record(_PID, _TID, success=True)
        assert get_state(_PID, _TID) == "closed"
        assert is_open(_PID, _TID) is False

    def test_half_open_probe_failure_reopens_circuit(self):
        state = cb._get(_PID, _TID)
        state.opened_at = time.monotonic() - (cb._RESET_SECS + 1)
        is_open(_PID, _TID)  # consume probe
        record(_PID, _TID, success=False)
        assert get_state(_PID, _TID) == "open"
        assert is_open(_PID, _TID) is True

    def test_reset_force_closes(self):
        for _ in range(cb._FAILURE_THRESHOLD):
            record(_PID, _TID, success=False)
        assert get_state(_PID, _TID) == "open"
        reset(_PID, _TID)
        assert get_state(_PID, _TID) == "closed"

    def test_independent_keys_do_not_interfere(self):
        for _ in range(cb._FAILURE_THRESHOLD):
            record(_PID, "tool-A", success=False)
        assert get_state(_PID, "tool-A") == "open"
        assert get_state(_PID, "tool-B") == "closed"


# ═══════════════════════════════════════════════════════════════════════════════
# 2. executor.py integration
# ═══════════════════════════════════════════════════════════════════════════════

def _make_stream_mock(body: bytes, status_code: int, content_type: str = "application/json"):
    async def _aiter():
        yield body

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

    return client_ctx, client


_TOOL_ID = "dddddddd-0000-0000-0000-000000000001"
_PROJ_ID = "aaaaaaaa-0000-0000-0000-000000000001"


def _make_pool():
    pool = MagicMock()
    conn = MagicMock()
    conn.__aenter__ = AsyncMock(return_value=conn)
    conn.__aexit__ = AsyncMock(return_value=False)
    conn.execute = AsyncMock(return_value="INSERT 1")
    conn.fetchrow = AsyncMock(return_value=None)
    pool.acquire = MagicMock(return_value=conn)
    return pool


def _tool_row(timeout_ms: int = 15000) -> dict:
    from uuid import UUID
    return {
        "id": UUID(_TOOL_ID),
        "kind": "http",
        "spec": {"method": "GET", "url": "https://example.com/api"},
        "input_schema": {},
        "requires_confirmation": False,
        "enabled": True,
        "allowed_domains": None,
        "timeout_ms": timeout_ms,
    }


class TestExecutorTimeout:
    def setup_method(self):
        reset(_PROJ_ID, _TOOL_ID)

    @pytest.mark.asyncio
    async def test_custom_timeout_passed_to_httpx(self):
        """executor passes tool_row.timeout_ms / 1000 to httpx.AsyncClient."""
        import json
        from uuid import UUID
        from server.tools.executor import execute_tool

        ok_body = json.dumps({"ok": True}).encode()
        mock_client_ctx, mock_client = _make_stream_mock(ok_body, 200)
        pool = _make_pool()

        captured_timeout = []

        original_AsyncClient = __import__("httpx").AsyncClient

        class _CapturingClient:
            def __init__(self, **kwargs):
                captured_timeout.append(kwargs.get("timeout"))
                self._inner = original_AsyncClient(**kwargs)

            async def __aenter__(self):
                return mock_client

            async def __aexit__(self, *a):
                pass

        with patch("httpx.AsyncClient", _CapturingClient):
            result = await execute_tool(
                tool_row=_tool_row(timeout_ms=5000),
                arguments={},
                project_id=UUID(_PROJ_ID),
                pool=pool,
                dry_run=True,
            )

        assert result.status == "ok"
        assert captured_timeout == [5.0]

    @pytest.mark.asyncio
    async def test_default_timeout_when_not_set(self):
        """Falls back to _HTTP_TIMEOUT (15 s) when timeout_ms is absent."""
        import json
        from uuid import UUID
        from server.tools.executor import execute_tool, _HTTP_TIMEOUT

        ok_body = json.dumps({"ok": True}).encode()
        mock_client_ctx, mock_client = _make_stream_mock(ok_body, 200)
        pool = _make_pool()

        captured_timeout = []

        class _CapturingClient:
            def __init__(self, **kwargs):
                captured_timeout.append(kwargs.get("timeout"))

            async def __aenter__(self):
                return mock_client

            async def __aexit__(self, *a):
                pass

        row = _tool_row()
        row.pop("timeout_ms")  # simulate missing column (old row)

        with patch("httpx.AsyncClient", _CapturingClient):
            await execute_tool(
                tool_row=row,
                arguments={},
                project_id=UUID(_PROJ_ID),
                pool=pool,
                dry_run=True,
            )

        assert captured_timeout == [_HTTP_TIMEOUT]


class TestExecutorCircuitBreaker:
    def setup_method(self):
        reset(_PROJ_ID, _TOOL_ID)

    @pytest.mark.asyncio
    async def test_open_circuit_returns_error_without_http_call(self):
        """When circuit is OPEN, executor returns circuit_open immediately."""
        import json
        from uuid import UUID
        from server.tools.executor import execute_tool

        # Manually open the circuit
        state = cb._get(_PROJ_ID, _TOOL_ID)
        state.opened_at = time.monotonic()  # just opened

        pool = _make_pool()
        http_called = []

        async def _fake_http(spec, args, timeout_s=15.0):
            http_called.append(True)
            from server.tools.executor import ToolResult
            return ToolResult(status="ok", body={})

        with patch("server.tools.executor._execute_http", side_effect=_fake_http):
            result = await execute_tool(
                tool_row=_tool_row(),
                arguments={},
                project_id=UUID(_PROJ_ID),
                pool=pool,
                dry_run=True,
            )

        assert result.status == "error"
        assert "paused" in (result.error or "") or "temporarily" in (result.error or "")
        assert not http_called, "HTTP must not be called when circuit is open"

    @pytest.mark.asyncio
    async def test_circuit_opens_after_five_failures(self):
        """Five consecutive 500 responses trip the breaker."""
        import json
        from uuid import UUID
        from server.tools.executor import execute_tool

        error_body = json.dumps({"error": "server error"}).encode()
        pool = _make_pool()

        for _ in range(cb._FAILURE_THRESHOLD):
            mock_client_ctx, mock_client = _make_stream_mock(error_body, 500)
            with patch("httpx.AsyncClient", return_value=mock_client_ctx):
                await execute_tool(
                    tool_row=_tool_row(),
                    arguments={},
                    project_id=UUID(_PROJ_ID),
                    pool=pool,
                    dry_run=True,
                )

        assert get_state(_PROJ_ID, _TOOL_ID) == "open"

    @pytest.mark.asyncio
    async def test_half_open_success_closes_circuit(self):
        """A successful probe after the reset period closes the circuit."""
        import json
        from uuid import UUID
        from server.tools.executor import execute_tool

        # Pre-open the circuit and advance past the reset window
        state = cb._get(_PROJ_ID, _TOOL_ID)
        state.opened_at = time.monotonic() - (cb._RESET_SECS + 1)
        assert get_state(_PROJ_ID, _TOOL_ID) == "half_open"

        ok_body = json.dumps({"ok": True}).encode()
        pool = _make_pool()

        mock_client_ctx, mock_client = _make_stream_mock(ok_body, 200)
        with patch("httpx.AsyncClient", return_value=mock_client_ctx):
            result = await execute_tool(
                tool_row=_tool_row(),
                arguments={},
                project_id=UUID(_PROJ_ID),
                pool=pool,
                dry_run=True,
            )

        assert result.status == "ok"
        assert get_state(_PROJ_ID, _TOOL_ID) == "closed"

    @pytest.mark.asyncio
    async def test_half_open_failure_reopens_circuit(self):
        """A failing probe reopens the circuit."""
        import json
        from uuid import UUID
        from server.tools.executor import execute_tool

        state = cb._get(_PROJ_ID, _TOOL_ID)
        state.opened_at = time.monotonic() - (cb._RESET_SECS + 1)

        error_body = json.dumps({"error": "still broken"}).encode()
        pool = _make_pool()

        mock_client_ctx, mock_client = _make_stream_mock(error_body, 503)
        with patch("httpx.AsyncClient", return_value=mock_client_ctx):
            result = await execute_tool(
                tool_row=_tool_row(),
                arguments={},
                project_id=UUID(_PROJ_ID),
                pool=pool,
                dry_run=True,
            )

        assert result.status == "error"
        assert get_state(_PROJ_ID, _TOOL_ID) == "open"
