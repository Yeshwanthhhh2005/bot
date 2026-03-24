"""
Phase C: Usage tracking utilities.

check_query_limit   — raises HTTP 402 if user is over monthly query limit
check_document_limit— raises HTTP 402 if user is over monthly document limit
increment_query_usage    — upsert usage count for current month
increment_document_usage — upsert document count for current month
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException

logger = logging.getLogger(__name__)


def _current_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


async def _get_limits(pool, user_id: UUID) -> tuple[int, int]:
    """Return (query_limit, document_limit) for the user's active plan."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT p.query_limit, p.document_limit
               FROM subscriptions s JOIN plans p ON p.id = s.plan_id
               WHERE s.user_id = $1""",
            user_id,
        )
    if row:
        return int(row["query_limit"]), int(row["document_limit"])
    return 500, 5  # default free tier limits


async def _get_usage(pool, user_id: UUID, month: str) -> tuple[int, int]:
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT query_count, document_count FROM usage_tracking WHERE user_id=$1 AND month=$2",
            user_id, month,
        )
    if row:
        return int(row["query_count"]), int(row["document_count"])
    return 0, 0


async def check_query_limit(pool, user_id: UUID) -> None:
    """Raise HTTP 402 if the user has exceeded their monthly query limit."""
    try:
        month = _current_month()
        query_limit, _ = await _get_limits(pool, user_id)
        query_count, _ = await _get_usage(pool, user_id, month)
        if query_count >= query_limit:
            raise HTTPException(
                402,
                detail=f"Monthly query limit reached ({query_limit}). Upgrade your plan to continue.",
            )
    except HTTPException:
        raise
    except Exception as e:
        logger.warning("check_query_limit error (non-fatal): %s", e)


async def check_document_limit(pool, user_id: UUID) -> None:
    """Raise HTTP 402 if the user has exceeded their monthly document limit."""
    try:
        month = _current_month()
        _, doc_limit = await _get_limits(pool, user_id)
        _, doc_count = await _get_usage(pool, user_id, month)
        if doc_count >= doc_limit:
            raise HTTPException(
                402,
                detail=f"Document limit reached ({doc_limit}). Upgrade your plan to upload more.",
            )
    except HTTPException:
        raise
    except Exception as e:
        logger.warning("check_document_limit error (non-fatal): %s", e)


async def increment_query_usage(pool, user_id: UUID) -> None:
    """Upsert query usage count for the current month."""
    try:
        month = _current_month()
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO usage_tracking (user_id, month, query_count, document_count)
                   VALUES ($1, $2, 1, 0)
                   ON CONFLICT (user_id, month) DO UPDATE SET query_count = usage_tracking.query_count + 1""",
                user_id, month,
            )
    except Exception as e:
        logger.warning("increment_query_usage error (non-fatal): %s", e)


async def increment_document_usage(pool, user_id: UUID) -> None:
    """Upsert document upload count for the current month."""
    try:
        month = _current_month()
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO usage_tracking (user_id, month, query_count, document_count)
                   VALUES ($1, $2, 0, 1)
                   ON CONFLICT (user_id, month) DO UPDATE SET document_count = usage_tracking.document_count + 1""",
                user_id, month,
            )
    except Exception as e:
        logger.warning("increment_document_usage error (non-fatal): %s", e)
