"""
Tests for plan limits and usage tracking (server/usage.py).

- check_query_limit  → raises 402 when monthly usage >= plan limit
- check_query_limit  → does not raise when usage is under limit
- check_document_limit → raises 402 when document count >= plan limit
- increment_query_usage → executes the upsert SQL with correct parameters
"""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from fastapi import HTTPException

from server.usage import (
    check_document_limit,
    check_query_limit,
    increment_query_usage,
)

# Opt-out of conftest's auto-mocked Pro plan — these tests exercise the
# quota gate itself and need to set their own plan limits.
pytestmark = pytest.mark.no_default_plan

# ── Constants ─────────────────────────────────────────────────────────────────

TEST_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000042")

_FREE_PLAN = {
    "id": "free", "name": "Free", "query_limit": 10, "document_limit": 3,
    "project_limit": 1, "max_file_size_mb": 5, "max_api_keys": 0,
    "max_scrape_pages": 0, "rate_limit_per_min": 5, "allow_streaming": False,
    "allow_handoff": False, "allow_export": False, "allow_remove_branding": False,
    "allow_custom_css": False, "allow_url_scraping": False,
    "analytics_level": "basic", "themes_available": "limited",
    "support_level": "none", "price_usd_cents": 0, "price_inr_paise": 0,
}

_STARTER_PLAN = {
    **_FREE_PLAN,
    "id": "starter", "name": "Starter",
    "query_limit": 1000, "document_limit": 25,
    "project_limit": 3, "max_api_keys": 2, "rate_limit_per_min": 30,
}


# ── Pool helpers ──────────────────────────────────────────────────────────────

def _make_pool(fetchrow_side_effect=None, fetchrow_return=None):
    conn = MagicMock()
    if fetchrow_side_effect is not None:
        conn.fetchrow = AsyncMock(side_effect=fetchrow_side_effect)
    else:
        conn.fetchrow = AsyncMock(return_value=fetchrow_return)
    conn.execute = AsyncMock(return_value="UPDATE 1")
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)
    pool._conn = conn
    return pool, conn


# ── check_query_limit ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_query_limit_raises_402_when_at_limit():
    """check_query_limit raises HTTP 402 when monthly usage equals the plan limit."""
    usage_row = {"query_count": 10}   # at the free-plan limit of 10

    pool, _ = _make_pool(fetchrow_side_effect=[usage_row])

    with patch("server.usage.get_plan_for_user", AsyncMock(return_value=_FREE_PLAN)):
        with pytest.raises(HTTPException) as exc_info:
            await check_query_limit(pool, TEST_USER_ID)

    assert exc_info.value.status_code == 402
    # Response body should point to /pricing
    assert exc_info.value.detail["upgrade_url"] == "/pricing"


@pytest.mark.asyncio
async def test_query_limit_raises_402_when_over_limit():
    """check_query_limit raises HTTP 402 when usage exceeds the plan limit."""
    usage_row = {"query_count": 15}   # over the free-plan limit of 10

    pool, _ = _make_pool(fetchrow_side_effect=[usage_row])

    with patch("server.usage.get_plan_for_user", AsyncMock(return_value=_FREE_PLAN)):
        with pytest.raises(HTTPException) as exc_info:
            await check_query_limit(pool, TEST_USER_ID)

    assert exc_info.value.status_code == 402


@pytest.mark.asyncio
async def test_query_limit_allows_when_under_limit():
    """check_query_limit does not raise when usage is below the plan limit."""
    usage_row = {"query_count": 50}   # well under the 1000-query starter limit

    pool, _ = _make_pool(fetchrow_side_effect=[usage_row])

    with patch("server.usage.get_plan_for_user", AsyncMock(return_value=_STARTER_PLAN)):
        # Should complete without raising
        await check_query_limit(pool, TEST_USER_ID)


@pytest.mark.asyncio
async def test_query_limit_allows_when_no_usage_row():
    """check_query_limit treats a missing usage row as zero usage."""
    pool, _ = _make_pool(fetchrow_side_effect=[None])  # no usage row yet

    with patch("server.usage.get_plan_for_user", AsyncMock(return_value=_FREE_PLAN)):
        # 0 < 10 → should not raise
        await check_query_limit(pool, TEST_USER_ID)


# ── check_document_limit ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_document_limit_raises_402_when_at_limit():
    """check_document_limit raises HTTP 402 when doc count equals the plan limit."""
    doc_count_row = {"n": 3}    # at the free-plan limit of 3

    pool, _ = _make_pool(fetchrow_side_effect=[doc_count_row])

    with patch("server.usage.get_plan_for_user", AsyncMock(return_value=_FREE_PLAN)):
        with pytest.raises(HTTPException) as exc_info:
            await check_document_limit(pool, TEST_USER_ID)

    assert exc_info.value.status_code == 402


@pytest.mark.asyncio
async def test_document_limit_allows_when_under_limit():
    """check_document_limit does not raise when document count is under the limit."""
    doc_count_row = {"n": 10}   # 10 docs, starter plan allows 25

    pool, _ = _make_pool(fetchrow_side_effect=[doc_count_row])

    with patch("server.usage.get_plan_for_user", AsyncMock(return_value=_STARTER_PLAN)):
        await check_document_limit(pool, TEST_USER_ID)


# ── increment_query_usage ─────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_increment_query_usage_executes_upsert():
    """increment_query_usage calls conn.execute with the upsert SQL once."""
    pool, conn = _make_pool()

    await increment_query_usage(pool, TEST_USER_ID)

    conn.execute.assert_called_once()
    sql, *args = conn.execute.call_args[0]
    assert "usage_tracking" in sql
    assert "query_count" in sql
    # First positional arg after the SQL should be the user_id
    assert args[0] == TEST_USER_ID


@pytest.mark.asyncio
async def test_increment_query_usage_survives_db_error():
    """increment_query_usage swallows DB exceptions (non-fatal path)."""
    pool, conn = _make_pool()
    conn.execute = AsyncMock(side_effect=Exception("DB connection lost"))

    # Should not raise
    await increment_query_usage(pool, TEST_USER_ID)
