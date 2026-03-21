"""
Phase 6: Analytics API — query metrics and performance stats from queries table.
GET /api/analytics/queries?start=&end=&project_id= → counts by day, top questions, avg response time.
GET /api/analytics/performance?project_id= → avg/p95 response time, total queries.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Request, HTTPException, Query
from pydantic import BaseModel

from server.auth import TokenData, get_current_user
from server.database import get_pool

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/analytics", tags=["analytics"])


async def _get_user_default_project(pool, user_id: UUID) -> UUID:
    """Return the user's first project. Raises 404 if the user has no projects."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id FROM projects WHERE user_id = $1 ORDER BY created_at ASC LIMIT 1",
            user_id,
        )
    if not row:
        raise HTTPException(404, detail="No project found. Please complete login to initialize your workspace.")
    return row["id"]


async def _verify_project_ownership(pool, project_id: UUID, user_id: UUID) -> None:
    """Raise 404 if project_id does not belong to user_id."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id FROM projects WHERE id = $1 AND user_id = $2",
            project_id, user_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")


class QueriesByDay(BaseModel):
    date: str
    count: int


class TopQuestion(BaseModel):
    question: str
    count: int


class AnalyticsQueriesOut(BaseModel):
    queries_by_day: list[QueriesByDay]
    top_questions: list[TopQuestion]
    total_queries: int
    avg_response_time_ms: float | None


class PerformanceOut(BaseModel):
    avg_response_time_ms: float | None
    p95_response_time_ms: float | None
    total_queries: int
    period_start: str | None
    period_end: str | None


@router.get("/queries", response_model=AnalyticsQueriesOut)
async def get_analytics_queries(
    request: Request,
    start: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    end: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    project_id: UUID | None = Query(default=None),
    current_user: TokenData = Depends(get_current_user),
) -> AnalyticsQueriesOut:
    """
    Phase 6: Query analytics. Returns number of queries by day, top 5 questions, total count, avg response time.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    if project_id:
        await _verify_project_ownership(pool, project_id, current_user.user_id)
        pid = project_id
    else:
        pid = await _get_user_default_project(pool, current_user.user_id)
    request_id = getattr(request.state, "correlation_id", "") or ""
    logger.info("analytics queries project_id=%s request_id=%s", pid, request_id)
    end_d = end or date.today()
    start_d = start or (end_d - timedelta(days=30))
    if start_d > end_d:
        start_d, end_d = end_d, start_d

    async with pool.acquire() as conn:
        # Queries by day (date truncate)
        rows_day = await conn.fetch(
            """
            SELECT date(created_at) AS d, count(*) AS c
            FROM queries
            WHERE project_id = $1 AND date(created_at) >= $2 AND date(created_at) <= $3
            GROUP BY date(created_at)
            ORDER BY d
            """,
            pid,
            start_d,
            end_d,
        )
        queries_by_day = [QueriesByDay(date=str(r["d"]), count=r["c"]) for r in rows_day]

        # Top 5 questions by frequency (exact phrase)
        rows_top = await conn.fetch(
            """
            SELECT question, count(*) AS c
            FROM queries
            WHERE project_id = $1 AND date(created_at) >= $2 AND date(created_at) <= $3
            GROUP BY question
            ORDER BY c DESC
            LIMIT 5
            """,
            pid,
            start_d,
            end_d,
        )
        top_questions = [TopQuestion(question=r["question"], count=r["c"]) for r in rows_top]

        # Totals and avg response time
        row_agg = await conn.fetchrow(
            """
            SELECT count(*) AS total, avg(response_time_ms) AS avg_ms
            FROM queries
            WHERE project_id = $1 AND date(created_at) >= $2 AND date(created_at) <= $3
            """,
            pid,
            start_d,
            end_d,
        )
    total_queries = row_agg["total"] or 0
    avg_ms = float(row_agg["avg_ms"]) if row_agg["avg_ms"] is not None else None

    return AnalyticsQueriesOut(
        queries_by_day=queries_by_day,
        top_questions=top_questions,
        total_queries=total_queries,
        avg_response_time_ms=round(avg_ms, 2) if avg_ms is not None else None,
    )


@router.get("/performance", response_model=PerformanceOut)
async def get_analytics_performance(
    request: Request,
    project_id: UUID | None = Query(default=None),
    days: int = Query(default=30, ge=1, le=365),
    current_user: TokenData = Depends(get_current_user),
) -> PerformanceOut:
    """
    Phase 6: Performance metrics — avg and p95 LLM response time, total queries in period.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    if project_id:
        await _verify_project_ownership(pool, project_id, current_user.user_id)
        pid = project_id
    else:
        pid = await _get_user_default_project(pool, current_user.user_id)
    request_id = getattr(request.state, "correlation_id", "") or ""
    logger.info("analytics performance project_id=%s request_id=%s", pid, request_id)
    end_d = date.today()
    start_d = end_d - timedelta(days=days)

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT
                count(*) AS total,
                avg(response_time_ms) AS avg_ms,
                percentile_cont(0.95) WITHIN GROUP (ORDER BY response_time_ms) AS p95_ms
            FROM queries
            WHERE project_id = $1 AND date(created_at) >= $2 AND date(created_at) <= $3
            """,
            pid,
            start_d,
            end_d,
        )
    total = row["total"] or 0
    avg_ms = float(row["avg_ms"]) if row["avg_ms"] is not None else None
    p95_ms = float(row["p95_ms"]) if row["p95_ms"] is not None else None

    return PerformanceOut(
        avg_response_time_ms=round(avg_ms, 2) if avg_ms is not None else None,
        p95_response_time_ms=round(p95_ms, 2) if p95_ms is not None else None,
        total_queries=total,
        period_start=str(start_d),
        period_end=str(end_d),
    )
