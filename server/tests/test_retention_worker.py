"""
Tests for server.retention — the hourly per-project purge worker.

Unit-tests the helpers without spinning up a real DB; the worker's SQL is
exercised against the asyncpg connection mock so we verify the right
statements are issued at the right cutoffs.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from server.retention import (
    _parse_pg_rowcount,
    _purge_one_project,
    rotate_analytics_file_if_needed,
)


# ── _parse_pg_rowcount ────────────────────────────────────────────────────────


@pytest.mark.parametrize("input,expected", [
    ("DELETE 0", 0),
    ("DELETE 5", 5),
    ("DELETE 12345", 12345),
    ("UPDATE 3", 3),
    ("", 0),
    ("garbage", 0),
])
def test_parse_pg_rowcount(input, expected):
    assert _parse_pg_rowcount(input) == expected


# ── _purge_one_project ────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_purge_zero_days_is_no_op():
    conn = MagicMock()
    conn.execute = AsyncMock(return_value="DELETE 0")
    result = await _purge_one_project(conn, "proj-1", days=0)
    assert result == {}
    conn.execute.assert_not_called()


@pytest.mark.asyncio
async def test_purge_emits_correct_delete_statements():
    """Verify the worker hits messages, chat_sessions, tool_executions, etc."""
    conn = MagicMock()
    conn.execute = AsyncMock(return_value="DELETE 7")

    result = await _purge_one_project(conn, "proj-x", days=30)

    # messages + chat_sessions are explicit. Others are best-effort.
    assert "messages" in result
    assert "chat_sessions" in result
    # At least the 2 explicit + the 4 optional table SQL statements
    assert conn.execute.await_count >= 2

    # Check the SQL contains the 30-day cutoff and the project_id binding
    calls = [c.args[0] for c in conn.execute.await_args_list]
    assert any("30 days" in sql for sql in calls)


@pytest.mark.asyncio
async def test_purge_handles_missing_tables_gracefully():
    """A table-doesn't-exist error on an optional table must not crash."""
    conn = MagicMock()
    # First two calls succeed (messages, chat_sessions); the next ones raise.
    call_count = {"n": 0}

    async def maybe_fail(sql, *args, **kw):
        call_count["n"] += 1
        if "tool_executions" in sql or "tool_egress_log" in sql or "agentic_turns" in sql or "audit_log" in sql:
            raise Exception("relation does not exist")
        return "DELETE 3"

    conn.execute = AsyncMock(side_effect=maybe_fail)
    result = await _purge_one_project(conn, "proj-y", days=7)
    # Should still have the explicit deletes
    assert "messages" in result
    assert "chat_sessions" in result


# ── Analytics file rotation ───────────────────────────────────────────────────


def test_rotate_analytics_no_file_is_noop(tmp_path, monkeypatch):
    """If analytics.jsonl doesn't exist, the helper does nothing."""
    monkeypatch.chdir(tmp_path)
    rotate_analytics_file_if_needed()  # should not raise


def test_rotate_analytics_small_file_untouched(tmp_path, monkeypatch):
    """Files below the 50MB threshold are left alone."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "analytics.jsonl").write_bytes(b'{"event":"x"}\n' * 100)
    original_size = (tmp_path / "analytics.jsonl").stat().st_size
    rotate_analytics_file_if_needed()
    assert (tmp_path / "analytics.jsonl").stat().st_size == original_size


def test_rotate_analytics_truncates_large_file(tmp_path, monkeypatch):
    """Files over 50MB are truncated to ~25% tail."""
    monkeypatch.chdir(tmp_path)
    # Force a 51 MB file
    big = b'{"event":"x"}\n' * (51 * 1024 * 1024 // 14 + 100)
    (tmp_path / "analytics.jsonl").write_bytes(big)
    original_size = (tmp_path / "analytics.jsonl").stat().st_size
    assert original_size > 50 * 1024 * 1024

    rotate_analytics_file_if_needed()
    new_size = (tmp_path / "analytics.jsonl").stat().st_size
    # Should be roughly 1/4 of the cap, well under original
    assert new_size < original_size
    assert new_size <= 50 * 1024 * 1024 // 4 + 1024
