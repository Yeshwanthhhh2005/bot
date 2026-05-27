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
# Query-pack model: a user is blocked when subscriptions.remaining_queries
# hits 0. There is no per-month rollup any more — every successful chat turn
# atomically debits one unit from a lifetime balance.

# Shape of the row that ``check_query_limit`` reads from ``subscriptions``.
def _sub_row(remaining: int, purchased: int = 0) -> dict:
    return {"remaining_queries": remaining, "total_queries_purchased": purchased}


# ``_has_unlimited_access`` runs before the balance check; it reads
# ``users.is_admin``. Return False so the gate isn't bypassed.
_NON_ADMIN_USER_ROW = {"is_admin": False}


@pytest.mark.asyncio
async def test_query_limit_raises_402_when_at_limit():
    """check_query_limit raises HTTP 402 when remaining_queries hits zero."""
    pool, _ = _make_pool(fetchrow_side_effect=[
        _NON_ADMIN_USER_ROW,        # _has_unlimited_access lookup
        _sub_row(remaining=0, purchased=15),
    ])

    with patch("server.usage.get_plan_for_user", AsyncMock(return_value=_FREE_PLAN)):
        with pytest.raises(HTTPException) as exc_info:
            await check_query_limit(pool, TEST_USER_ID)

    assert exc_info.value.status_code == 402
    assert exc_info.value.detail["upgrade_url"] == "/app/pricing"


@pytest.mark.asyncio
async def test_query_limit_raises_402_when_over_limit():
    """check_query_limit still raises if the balance somehow went negative."""
    # Defence-in-depth: the guarded UPDATE in increment_query_usage prevents
    # this, but the read path should treat <0 the same as 0.
    pool, _ = _make_pool(fetchrow_side_effect=[
        _NON_ADMIN_USER_ROW,
        _sub_row(remaining=-3, purchased=15),
    ])

    with patch("server.usage.get_plan_for_user", AsyncMock(return_value=_FREE_PLAN)):
        with pytest.raises(HTTPException) as exc_info:
            await check_query_limit(pool, TEST_USER_ID)

    assert exc_info.value.status_code == 402


@pytest.mark.asyncio
async def test_query_limit_allows_when_under_limit():
    """check_query_limit does not raise when remaining_queries > 0."""
    pool, _ = _make_pool(fetchrow_side_effect=[
        _NON_ADMIN_USER_ROW,
        _sub_row(remaining=950, purchased=1000),
    ])

    with patch("server.usage.get_plan_for_user", AsyncMock(return_value=_STARTER_PLAN)):
        await check_query_limit(pool, TEST_USER_ID)


@pytest.mark.asyncio
async def test_query_limit_allows_when_no_usage_row():
    """First-time users get the 15-query free bonus auto-seeded; no 402."""
    pool, conn = _make_pool(fetchrow_side_effect=[
        _NON_ADMIN_USER_ROW,
        None,   # subscriptions.fetchrow returns nothing — auto-seed path
    ])

    with patch("server.usage.get_plan_for_user", AsyncMock(return_value=_FREE_PLAN)):
        await check_query_limit(pool, TEST_USER_ID)

    # And the auto-seed INSERT should have fired.
    insert_call = conn.execute.call_args
    assert insert_call is not None
    assert "INSERT INTO subscriptions" in insert_call[0][0]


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
    """increment_query_usage runs the guarded debit and mirrors to usage_tracking.

    After the Phase Query-Packs migration the function does TWO writes per
    call: a guarded UPDATE on subscriptions.remaining_queries (via fetchval)
    and an analytics mirror INSERT into usage_tracking.
    """
    # _has_unlimited_access reads users.is_admin first.
    pool, conn = _make_pool(fetchrow_return=_NON_ADMIN_USER_ROW)
    conn.fetchval = AsyncMock(return_value=9)  # remaining after debit

    await increment_query_usage(pool, TEST_USER_ID)

    # The guarded UPDATE on subscriptions (fetchval).
    conn.fetchval.assert_called_once()
    update_sql = conn.fetchval.call_args[0][0]
    assert "UPDATE subscriptions" in update_sql
    assert "remaining_queries = remaining_queries - 1" in update_sql
    assert "remaining_queries > 0" in update_sql  # the guard
    assert conn.fetchval.call_args[0][1] == TEST_USER_ID

    # The analytics mirror INSERT into usage_tracking.
    conn.execute.assert_called_once()
    mirror_sql = conn.execute.call_args[0][0]
    assert "usage_tracking" in mirror_sql
    assert "query_count" in mirror_sql


@pytest.mark.asyncio
async def test_increment_query_usage_survives_db_error():
    """increment_query_usage swallows DB exceptions (non-fatal path)."""
    pool, conn = _make_pool()
    conn.execute = AsyncMock(side_effect=Exception("DB connection lost"))

    # Should not raise
    await increment_query_usage(pool, TEST_USER_ID)
