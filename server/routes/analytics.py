"""
Phase 5 + 6: Advanced Analytics — query metrics, knowledge gaps, satisfaction trends,
topic analysis, data export, and dashboard summary.

GET /api/analytics/queries       — query volume by day, top questions, avg response time
GET /api/analytics/performance   — avg/p95 response time, total queries
GET /api/analytics/unanswered    — knowledge gaps (low-similarity queries)
GET /api/analytics/satisfaction  — satisfaction trend by day (thumbs up/down)
GET /api/analytics/top-topics    — most common keywords in questions
GET /api/analytics/export        — CSV or JSON file download
GET /api/analytics/summary       — single dashboard summary object
"""
from __future__ import annotations

import csv as csv_mod
import io
import json
import logging
import re
from collections import Counter
from datetime import date, timedelta
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from server.auth import TokenData, get_current_user
from server.database import get_pool
from server.permissions import check_project_permission
from server.usage import check_feature_access

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/analytics", tags=["Analytics"])


# ── Stop words for topic analysis ─────────────────────────────────────────────
_STOP_WORDS = {
    "the", "is", "a", "an", "how", "what", "do", "can", "i", "to", "in", "for",
    "of", "and", "or", "my", "your", "me", "you", "it", "this", "that", "with",
    "be", "are", "was", "were", "have", "has", "had", "will", "would", "could",
    "should", "not", "if", "on", "at", "by", "from", "about", "as", "get", "when",
    "where", "who", "which", "there", "here", "we", "they", "he", "she", "does",
    "did", "been", "being", "into", "than", "then", "so", "but", "up", "out", "use",
    "using", "also", "any", "all", "some", "more", "our", "their", "its",
    "just", "help", "need", "want", "like", "please", "tell", "show", "find",
    "make", "let", "know", "try", "see", "look", "go", "way", "much", "many",
    "other", "such", "new", "one", "two", "three", "per", "no", "yes", "why",
    "us", "him", "her", "them", "these", "those",
}


# ── Shared helpers ─────────────────────────────────────────────────────────────

async def _get_user_default_project(pool, user_id: UUID) -> UUID:
    """Return the user's first project (owned or team member). Raises 404 if none found."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT id FROM (
                   SELECT id, created_at FROM projects WHERE user_id = $1
                   UNION
                   SELECT p.id, p.created_at FROM projects p
                   JOIN team_members tm ON tm.project_id = p.id
                   WHERE tm.user_id = $1 AND tm.status = 'active'
               ) sub
               ORDER BY created_at ASC LIMIT 1""",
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


# ── Response models ────────────────────────────────────────────────────────────

class QueriesByDay(BaseModel):
    date: str = Field(..., description="Date in YYYY-MM-DD format", example="2024-01-15")
    count: int = Field(..., description="Number of queries on that day", example=42)


class TopQuestion(BaseModel):
    question: str = Field(..., description="The question text", example="How do I reset my password?")
    count: int = Field(..., description="Number of times this question was asked", example=7)


class AnalyticsQueriesOut(BaseModel):
    """Analytics for query volume over time."""
    queries_by_day: list[QueriesByDay] = Field(..., description="Query counts per day")
    top_questions: list[TopQuestion] = Field(..., description="Top 5 most asked questions")
    total_queries: int = Field(..., description="Total query count in the date range", example=350)
    avg_response_time_ms: Optional[float] = Field(None, description="Average response time in milliseconds", example=823.5)


class PerformanceOut(BaseModel):
    """Performance metrics for the chatbot."""
    avg_response_time_ms: Optional[float] = Field(None, description="Average LLM response time in ms", example=823.5)
    p95_response_time_ms: Optional[float] = Field(None, description="95th percentile response time in ms", example=1450.0)
    total_queries: int = Field(..., description="Total queries in the period", example=1240)
    period_start: Optional[str] = Field(None, description="Start date of measurement period", example="2024-01-01")
    period_end: Optional[str] = Field(None, description="End date of measurement period", example="2024-01-31")


class UnansweredItem(BaseModel):
    question: str = Field(..., description="The question the bot couldn't answer well", example="What is your refund policy for digital goods?")
    answer: str = Field(..., description="The bot's answer (likely generic or fallback)")
    max_similarity: Optional[float] = Field(None, description="Similarity score (lower = worse match)", example=0.18)
    created_at: str = Field(..., description="When the query was made (ISO 8601)", example="2024-01-15T09:23:00")


class UnansweredOut(BaseModel):
    """Knowledge gaps — questions the bot couldn't answer well."""
    items: list[UnansweredItem] = Field(..., description="List of unanswered/poorly answered queries")
    total: int = Field(..., description="Total count (before pagination)", example=23)
    offset: int = Field(..., description="Current pagination offset", example=0)
    limit: int = Field(..., description="Current page size", example=50)


class SatisfactionByDay(BaseModel):
    date: str = Field(..., description="Date in YYYY-MM-DD format", example="2024-01-15")
    total: int = Field(..., description="Total rated messages that day", example=15)
    positive: int = Field(..., description="Positive (thumbs up) count", example=12)
    negative: int = Field(..., description="Negative (thumbs down) count", example=3)
    score: float = Field(..., description="Satisfaction score as percentage (0–100)", example=80.0)


class SatisfactionOut(BaseModel):
    """Daily satisfaction scores derived from message ratings."""
    by_day: list[SatisfactionByDay] = Field(..., description="Satisfaction trend grouped by day")
    total_rated: int = Field(..., description="Total messages rated in the period", example=120)
    positive: int = Field(..., description="Total positive ratings", example=95)
    negative: int = Field(..., description="Total negative ratings", example=25)
    overall_score: float = Field(..., description="Overall satisfaction score as percentage", example=79.2)


class TopicItem(BaseModel):
    topic: str = Field(..., description="Keyword or phrase", example="password reset")
    count: int = Field(..., description="Number of questions mentioning this topic", example=24)
    avg_similarity: Optional[float] = Field(None, description="Avg similarity for questions with this topic", example=0.72)


class TopicsOut(BaseModel):
    """Most frequently mentioned topics in user questions."""
    topics: list[TopicItem] = Field(..., description="Top topics by frequency")


class SummaryOut(BaseModel):
    """Dashboard summary — all key metrics in one call."""
    total_queries: int = Field(..., description="All-time query count", example=5840)
    queries_this_month: int = Field(..., description="Queries in the current calendar month", example=312)
    queries_prev_month: int = Field(..., description="Queries in the previous calendar month (for MoM change)", example=280)
    queries_30_days: int = Field(..., description="Queries in the last 30 days", example=295)
    queries_today: int = Field(..., description="Queries today", example=14)
    avg_response_time_ms: Optional[float] = Field(None, description="Avg response time (last 30 days) in ms", example=823.5)
    avg_similarity: Optional[float] = Field(None, description="Avg similarity score (last 30 days)", example=0.68)
    satisfaction_score: Optional[float] = Field(None, description="Satisfaction percentage (last 30 days)", example=78.5)
    total_documents: int = Field(..., description="Total documents in the project", example=24)
    total_chunks: int = Field(..., description="Total embedded chunks", example=1840)
    unanswered_count: int = Field(..., description="Low-similarity queries in last 30 days", example=8)
    top_3_questions: list[str] = Field(..., description="3 most repeated questions")
    busiest_hour: Optional[int] = Field(None, description="Hour of day (0–23) with most queries", example=14)


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/queries", response_model=AnalyticsQueriesOut)
async def get_analytics_queries(
    request: Request,
    start: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    end: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    project_id: UUID | None = Query(default=None, description="Project UUID; defaults to your first project"),
    current_user: TokenData = Depends(get_current_user),
) -> AnalyticsQueriesOut:
    """
    Query analytics. Returns number of queries by day, top 5 questions, total count,
    and average response time for the selected date range.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    if project_id:
        await check_project_permission(pool, current_user.user_id, project_id, "view_analytics")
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
        rows_day = await conn.fetch(
            """
            SELECT date(created_at) AS d, count(*) AS c
            FROM queries
            WHERE project_id = $1 AND date(created_at) >= $2 AND date(created_at) <= $3
            GROUP BY date(created_at)
            ORDER BY d
            """,
            pid, start_d, end_d,
        )
        rows_top = await conn.fetch(
            """
            SELECT question, count(*) AS c
            FROM queries
            WHERE project_id = $1 AND date(created_at) >= $2 AND date(created_at) <= $3
            GROUP BY question
            ORDER BY c DESC
            LIMIT 5
            """,
            pid, start_d, end_d,
        )
        row_agg = await conn.fetchrow(
            """
            SELECT count(*) AS total, avg(response_time_ms) AS avg_ms
            FROM queries
            WHERE project_id = $1 AND date(created_at) >= $2 AND date(created_at) <= $3
            """,
            pid, start_d, end_d,
        )
    total_queries = row_agg["total"] or 0
    avg_ms = float(row_agg["avg_ms"]) if row_agg["avg_ms"] is not None else None
    return AnalyticsQueriesOut(
        queries_by_day=[QueriesByDay(date=str(r["d"]), count=r["c"]) for r in rows_day],
        top_questions=[TopQuestion(question=r["question"], count=r["c"]) for r in rows_top],
        total_queries=total_queries,
        avg_response_time_ms=round(avg_ms, 2) if avg_ms is not None else None,
    )


@router.get("/performance", response_model=PerformanceOut)
async def get_analytics_performance(
    request: Request,
    project_id: UUID | None = Query(default=None, description="Project UUID; defaults to your first project"),
    days: int = Query(default=30, ge=1, le=365, description="Number of days to look back"),
    current_user: TokenData = Depends(get_current_user),
) -> PerformanceOut:
    """
    Performance metrics — average and p95 LLM response time, total queries in the selected period.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    if project_id:
        await check_project_permission(pool, current_user.user_id, project_id, "view_analytics")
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
            pid, start_d, end_d,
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


@router.get("/unanswered", response_model=UnansweredOut)
async def get_unanswered_queries(
    project_id: UUID | None = Query(default=None, description="Project UUID; defaults to your first project"),
    start: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    end: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    threshold: float = Query(default=0.3, ge=0.0, le=1.0, description="Similarity threshold; queries below this are considered unanswered"),
    limit: int = Query(default=50, ge=1, le=100, description="Max results to return"),
    offset: int = Query(default=0, ge=0, description="Pagination offset"),
    current_user: TokenData = Depends(get_current_user),
) -> UnansweredOut:
    """
    Knowledge gaps — queries where max_similarity is below the threshold.
    Sorted by similarity ascending (worst matches first).
    Use these to identify topics missing from your uploaded documents.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    if project_id:
        await check_project_permission(pool, current_user.user_id, project_id, "view_analytics")
        pid = project_id
    else:
        pid = await _get_user_default_project(pool, current_user.user_id)
    end_d = end or date.today()
    start_d = start or (end_d - timedelta(days=30))
    if start_d > end_d:
        start_d, end_d = end_d, start_d

    async with pool.acquire() as conn:
        total_row = await conn.fetchrow(
            """SELECT count(*) AS n FROM queries
               WHERE project_id=$1
                 AND (max_similarity IS NULL OR max_similarity < $2)
                 AND date(created_at) >= $3 AND date(created_at) <= $4""",
            pid, threshold, start_d, end_d,
        )
        rows = await conn.fetch(
            """SELECT question, answer, max_similarity, created_at
               FROM queries
               WHERE project_id=$1
                 AND (max_similarity IS NULL OR max_similarity < $2)
                 AND date(created_at) >= $3 AND date(created_at) <= $4
               ORDER BY max_similarity ASC NULLS FIRST
               LIMIT $5 OFFSET $6""",
            pid, threshold, start_d, end_d, limit, offset,
        )
    total = int(total_row["n"]) if total_row else 0
    return UnansweredOut(
        items=[
            UnansweredItem(
                question=r["question"],
                answer=r["answer"] or "",
                max_similarity=r["max_similarity"],
                created_at=r["created_at"].isoformat(),
            )
            for r in rows
        ],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/satisfaction", response_model=SatisfactionOut)
async def get_satisfaction_stats(
    project_id: UUID | None = Query(default=None, description="Project UUID; defaults to your first project"),
    start: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    end: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    current_user: TokenData = Depends(get_current_user),
) -> SatisfactionOut:
    """
    Satisfaction trend — daily breakdown of thumbs-up vs thumbs-down ratings.
    Query the messages table for rated assistant messages, grouped by day.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    if project_id:
        await check_project_permission(pool, current_user.user_id, project_id, "view_analytics")
        pid = project_id
    else:
        pid = await _get_user_default_project(pool, current_user.user_id)
    end_d = end or date.today()
    start_d = start or (end_d - timedelta(days=30))
    if start_d > end_d:
        start_d, end_d = end_d, start_d

    async with pool.acquire() as conn:
        daily_rows = await conn.fetch(
            """SELECT
                 date(m.created_at) AS d,
                 count(*) FILTER (WHERE m.satisfaction IS NOT NULL) AS total_rated,
                 count(*) FILTER (WHERE m.satisfaction = 1)  AS positive,
                 count(*) FILTER (WHERE m.satisfaction = -1) AS negative
               FROM messages m
               JOIN chat_sessions s ON s.id = m.session_id
               WHERE s.project_id = $1
                 AND m.role = 'assistant'
                 AND m.satisfaction IS NOT NULL
                 AND date(m.created_at) >= $2 AND date(m.created_at) <= $3
               GROUP BY date(m.created_at)
               ORDER BY d""",
            pid, start_d, end_d,
        )
        totals_row = await conn.fetchrow(
            """SELECT
                 count(*) FILTER (WHERE m.satisfaction IS NOT NULL) AS total_rated,
                 count(*) FILTER (WHERE m.satisfaction = 1)  AS positive,
                 count(*) FILTER (WHERE m.satisfaction = -1) AS negative
               FROM messages m
               JOIN chat_sessions s ON s.id = m.session_id
               WHERE s.project_id = $1
                 AND m.role = 'assistant'
                 AND date(m.created_at) >= $2 AND date(m.created_at) <= $3""",
            pid, start_d, end_d,
        )

    by_day = []
    for r in daily_rows:
        total = int(r["total_rated"]) or 0
        pos = int(r["positive"])
        neg = int(r["negative"])
        score = round(pos / total * 100, 1) if total > 0 else 0.0
        by_day.append(SatisfactionByDay(date=str(r["d"]), total=total, positive=pos, negative=neg, score=score))

    total_rated = int(totals_row["total_rated"]) if totals_row else 0
    positive = int(totals_row["positive"]) if totals_row else 0
    negative = int(totals_row["negative"]) if totals_row else 0
    overall_score = round(positive / total_rated * 100, 1) if total_rated > 0 else 0.0
    return SatisfactionOut(
        by_day=by_day,
        total_rated=total_rated,
        positive=positive,
        negative=negative,
        overall_score=overall_score,
    )


@router.get("/top-topics", response_model=TopicsOut)
async def get_top_topics(
    project_id: UUID | None = Query(default=None, description="Project UUID; defaults to your first project"),
    limit: int = Query(default=10, ge=1, le=50, description="Number of topics to return"),
    current_user: TokenData = Depends(get_current_user),
) -> TopicsOut:
    """
    Top topics — most frequently mentioned keywords extracted from user questions.
    Stop words are filtered. Analyzes the last 90 days of queries (up to 500).
    Use to understand what your users care about most.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    if project_id:
        await check_project_permission(pool, current_user.user_id, project_id, "view_analytics")
        pid = project_id
    else:
        pid = await _get_user_default_project(pool, current_user.user_id)

    end_d = date.today()
    start_d = end_d - timedelta(days=90)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT question, max_similarity
               FROM queries
               WHERE project_id=$1 AND date(created_at) >= $2 AND date(created_at) <= $3
               LIMIT 500""",
            pid, start_d, end_d,
        )

    word_count: Counter = Counter()
    word_similarity: dict[str, list[float]] = {}
    for r in rows:
        words = re.findall(r"\b[a-z]{3,}\b", r["question"].lower())
        unique_words = set(words)
        for word in unique_words:
            if word not in _STOP_WORDS:
                word_count[word] += 1
                if r["max_similarity"] is not None:
                    word_similarity.setdefault(word, []).append(float(r["max_similarity"]))

    topics = []
    for word, count in word_count.most_common(limit):
        sims = word_similarity.get(word, [])
        avg_sim = round(sum(sims) / len(sims), 3) if sims else None
        topics.append(TopicItem(topic=word, count=count, avg_similarity=avg_sim))
    return TopicsOut(topics=topics)


@router.get("/export")
async def export_queries(
    project_id: UUID | None = Query(default=None, description="Project UUID; defaults to your first project"),
    format: str = Query(default="csv", description="Export format: 'csv' or 'json'"),
    start: date | None = Query(default=None, description="Start date (YYYY-MM-DD)"),
    end: date | None = Query(default=None, description="End date (YYYY-MM-DD)"),
    current_user: TokenData = Depends(get_current_user),
):
    """
    Export query data as a downloadable CSV or JSON file.
    Columns: timestamp, question, answer, sources, response_time_ms, max_similarity.
    Supports date range filtering. Maximum 5000 rows per export.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_feature_access(pool, current_user.user_id, "export")
    if project_id:
        await check_project_permission(pool, current_user.user_id, project_id, "export")
        pid = project_id
    else:
        pid = await _get_user_default_project(pool, current_user.user_id)

    end_d = end or date.today()
    start_d = start or (end_d - timedelta(days=30))
    if start_d > end_d:
        start_d, end_d = end_d, start_d

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT question, answer, sources, max_similarity, response_time_ms, created_at
               FROM queries
               WHERE project_id=$1
                 AND date(created_at) >= $2 AND date(created_at) <= $3
               ORDER BY created_at DESC
               LIMIT 5000""",
            pid, start_d, end_d,
        )

    fmt = (format or "csv").lower().strip()
    if fmt not in ("csv", "json"):
        fmt = "csv"

    if fmt == "json":
        data = [
            {
                "timestamp": r["created_at"].isoformat(),
                "question": r["question"],
                "answer": r["answer"] or "",
                "sources": json.loads(r["sources"]) if isinstance(r["sources"], str) else (r["sources"] or []),
                "response_time_ms": r["response_time_ms"],
                "max_similarity": r["max_similarity"],
            }
            for r in rows
        ]
        content = json.dumps(data, indent=2, default=str)
        return StreamingResponse(
            iter([content]),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="analytics-export.json"'},
        )

    buf = io.StringIO()
    writer = csv_mod.writer(buf)
    writer.writerow(["timestamp", "question", "answer", "sources", "response_time_ms", "max_similarity"])
    for r in rows:
        sources = r["sources"]
        if isinstance(sources, str):
            sources_str = sources
        elif sources is not None:
            sources_str = json.dumps(sources)
        else:
            sources_str = "[]"
        writer.writerow([
            r["created_at"].isoformat(),
            r["question"],
            r["answer"] or "",
            sources_str,
            r["response_time_ms"],
            r["max_similarity"],
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="analytics-export.csv"'},
    )


@router.get("/summary", response_model=SummaryOut)
async def get_analytics_summary(
    project_id: UUID | None = Query(default=None, description="Project UUID; defaults to your first project"),
    current_user: TokenData = Depends(get_current_user),
) -> SummaryOut:
    """
    Dashboard summary — all key metrics in a single call.
    Includes query counts (all-time, monthly, daily), response time, satisfaction score,
    document/chunk stats, unanswered count, top questions, and busiest hour.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    if project_id:
        await check_project_permission(pool, current_user.user_id, project_id, "view_analytics")
        pid = project_id
    else:
        pid = await _get_user_default_project(pool, current_user.user_id)

    from server.config import get_settings
    threshold = get_settings().rag_similarity_threshold

    async with pool.acquire() as conn:
        # All-time total
        total_row = await conn.fetchrow(
            "SELECT count(*) AS n FROM queries WHERE project_id=$1", pid
        )
        # This calendar month
        month_row = await conn.fetchrow(
            """SELECT count(*) AS n FROM queries
               WHERE project_id=$1
                 AND date_trunc('month', created_at) = date_trunc('month', now())""",
            pid,
        )
        # Previous calendar month
        prev_month_row = await conn.fetchrow(
            """SELECT count(*) AS n FROM queries
               WHERE project_id=$1
                 AND date_trunc('month', created_at) = date_trunc('month', now() - interval '1 month')""",
            pid,
        )
        # Last 30 days
        days30_row = await conn.fetchrow(
            "SELECT count(*) AS n FROM queries WHERE project_id=$1 AND created_at >= now() - interval '30 days'",
            pid,
        )
        # Today
        today_row = await conn.fetchrow(
            "SELECT count(*) AS n FROM queries WHERE project_id=$1 AND date(created_at) = current_date",
            pid,
        )
        # Last 30 days perf + similarity
        perf_row = await conn.fetchrow(
            """SELECT avg(response_time_ms) AS avg_ms, avg(max_similarity) AS avg_sim
               FROM queries
               WHERE project_id=$1 AND created_at >= now() - interval '30 days'""",
            pid,
        )
        # Satisfaction score (last 30 days)
        sat_row = await conn.fetchrow(
            """SELECT
                 count(*) FILTER (WHERE m.satisfaction IS NOT NULL) AS total_rated,
                 count(*) FILTER (WHERE m.satisfaction = 1) AS positive
               FROM messages m
               JOIN chat_sessions s ON s.id = m.session_id
               WHERE s.project_id=$1 AND m.role='assistant'
                 AND m.created_at >= now() - interval '30 days'""",
            pid,
        )
        # Total documents and chunks
        docs_row = await conn.fetchrow(
            "SELECT count(*) AS n FROM documents WHERE project_id=$1", pid
        )
        chunks_row = await conn.fetchrow(
            """SELECT count(*) AS n FROM chunks c
               JOIN documents d ON d.id = c.document_id
               WHERE d.project_id=$1""",
            pid,
        )
        # Unanswered (last 30 days)
        unanswered_row = await conn.fetchrow(
            """SELECT count(*) AS n FROM queries
               WHERE project_id=$1
                 AND (max_similarity IS NULL OR max_similarity < $2)
                 AND created_at >= now() - interval '30 days'""",
            pid, threshold,
        )
        # Top 3 questions
        top3_rows = await conn.fetch(
            """SELECT question, count(*) AS c FROM queries
               WHERE project_id=$1
               GROUP BY question ORDER BY c DESC LIMIT 3""",
            pid,
        )
        # Busiest hour of day
        busy_row = await conn.fetchrow(
            """SELECT EXTRACT(HOUR FROM created_at)::int AS h, count(*) AS c
               FROM queries WHERE project_id=$1
               GROUP BY h ORDER BY c DESC LIMIT 1""",
            pid,
        )

    total_queries = int(total_row["n"]) if total_row else 0
    queries_this_month = int(month_row["n"]) if month_row else 0
    queries_prev_month = int(prev_month_row["n"]) if prev_month_row else 0
    queries_30_days = int(days30_row["n"]) if days30_row else 0
    queries_today = int(today_row["n"]) if today_row else 0
    avg_ms = float(perf_row["avg_ms"]) if perf_row and perf_row["avg_ms"] is not None else None
    avg_sim = float(perf_row["avg_sim"]) if perf_row and perf_row["avg_sim"] is not None else None
    total_rated = int(sat_row["total_rated"]) if sat_row else 0
    positive = int(sat_row["positive"]) if sat_row else 0
    sat_score: Optional[float] = round(positive / total_rated * 100, 1) if total_rated > 0 else None
    total_documents = int(docs_row["n"]) if docs_row else 0
    total_chunks = int(chunks_row["n"]) if chunks_row else 0
    unanswered_count = int(unanswered_row["n"]) if unanswered_row else 0
    top_3_questions = [r["question"] for r in top3_rows]
    busiest_hour = int(busy_row["h"]) if busy_row else None

    return SummaryOut(
        total_queries=total_queries,
        queries_this_month=queries_this_month,
        queries_prev_month=queries_prev_month,
        queries_30_days=queries_30_days,
        queries_today=queries_today,
        avg_response_time_ms=round(avg_ms, 2) if avg_ms is not None else None,
        avg_similarity=round(avg_sim, 3) if avg_sim is not None else None,
        satisfaction_score=sat_score,
        total_documents=total_documents,
        total_chunks=total_chunks,
        unanswered_count=unanswered_count,
        top_3_questions=top_3_questions,
        busiest_hour=busiest_hour,
    )


# ── Business Metrics ─────────────────────────────────────────────────────────

@router.get("/business-metrics", response_model=dict)
async def get_business_metrics(
    project_id: UUID | None = Query(default=None),
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    current_user: TokenData = Depends(get_current_user),
):
    """
    Business-level KPIs: deflection rate, cost savings, satisfaction,
    resolution rate, peak hours, channel breakdown, top actions triggered.
    Requires Pro plan or above.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    from server.usage import check_feature_access
    await check_feature_access(pool, current_user.user_id, "export")  # Pro+

    if project_id:
        await check_project_permission(pool, current_user.user_id, project_id, "view_analytics")
        pid = project_id
    else:
        pid = await _get_user_default_project(pool, current_user.user_id)

    end_d = end or date.today()
    start_d = start or (end_d - timedelta(days=30))
    if start_d > end_d:
        start_d, end_d = end_d, start_d

    # Previous period (same duration)
    period_days = (end_d - start_d).days or 1
    prev_end = start_d
    prev_start = prev_end - timedelta(days=period_days)

    async with pool.acquire() as conn:
        # Total conversations in period
        total_conv = await conn.fetchrow(
            """SELECT count(*) AS n FROM chat_sessions
               WHERE project_id = $1
                 AND date(created_at) >= $2 AND date(created_at) <= $3""",
            pid, start_d, end_d,
        )
        # Handoffs (escalations)
        handoffs = await conn.fetchrow(
            """SELECT count(*) AS n FROM handoff_requests
               WHERE project_id = $1
                 AND date(created_at) >= $2 AND date(created_at) <= $3""",
            pid, start_d, end_d,
        )
        # Previous period handoffs
        prev_handoffs = await conn.fetchrow(
            """SELECT count(*) AS n FROM handoff_requests
               WHERE project_id = $1
                 AND date(created_at) >= $2 AND date(created_at) <= $3""",
            pid, prev_start, prev_end,
        )
        prev_conv = await conn.fetchrow(
            """SELECT count(*) AS n FROM chat_sessions
               WHERE project_id = $1
                 AND date(created_at) >= $2 AND date(created_at) <= $3""",
            pid, prev_start, prev_end,
        )
        # Avg response time
        rt_row = await conn.fetchrow(
            """SELECT avg(response_time_ms) AS avg_ms FROM queries
               WHERE project_id = $1
                 AND date(created_at) >= $2 AND date(created_at) <= $3""",
            pid, start_d, end_d,
        )
        prev_rt_row = await conn.fetchrow(
            """SELECT avg(response_time_ms) AS avg_ms FROM queries
               WHERE project_id = $1
                 AND date(created_at) >= $2 AND date(created_at) <= $3""",
            pid, prev_start, prev_end,
        )
        # Satisfaction
        sat_row = await conn.fetchrow(
            """SELECT
                 count(*) FILTER (WHERE m.satisfaction IS NOT NULL) AS total_rated,
                 count(*) FILTER (WHERE m.satisfaction = 1) AS positive,
                 count(*) FILTER (WHERE m.satisfaction = -1) AS negative
               FROM messages m
               JOIN chat_sessions s ON s.id = m.session_id
               WHERE s.project_id = $1 AND m.role = 'assistant'
                 AND date(m.created_at) >= $2 AND date(m.created_at) <= $3""",
            pid, start_d, end_d,
        )
        prev_sat_row = await conn.fetchrow(
            """SELECT
                 count(*) FILTER (WHERE m.satisfaction IS NOT NULL) AS total_rated,
                 count(*) FILTER (WHERE m.satisfaction = 1) AS positive
               FROM messages m
               JOIN chat_sessions s ON s.id = m.session_id
               WHERE s.project_id = $1 AND m.role = 'assistant'
                 AND date(m.created_at) >= $2 AND date(m.created_at) <= $3""",
            pid, prev_start, prev_end,
        )
        # Peak hours
        peak_rows = await conn.fetch(
            """SELECT EXTRACT(HOUR FROM created_at)::int AS hour, count(*) AS queries
               FROM queries
               WHERE project_id = $1
                 AND date(created_at) >= $2 AND date(created_at) <= $3
               GROUP BY hour ORDER BY queries DESC LIMIT 24""",
            pid, start_d, end_d,
        )
        # Channel breakdown
        channel_rows = await conn.fetch(
            """SELECT source AS channel,
                 count(DISTINCT id) AS conversations,
                 (SELECT count(*) FROM queries q WHERE q.session_id = cs.id) AS queries
               FROM chat_sessions cs
               WHERE project_id = $1
                 AND date(created_at) >= $2 AND date(created_at) <= $3
               GROUP BY source""",
            pid, start_d, end_d,
        )
        # Top actions from queries.answer text (approximate via keyword matching)
        # Actual action tracking could be added later; use handoffs + leads as proxies
        leads_row = await conn.fetchrow(
            """SELECT count(*) AS n FROM leads
               WHERE project_id = $1
                 AND date(created_at) >= $2 AND date(created_at) <= $3""",
            pid, start_d, end_d,
        )
        # Custom action executions
        action_rows = await conn.fetch(
            """SELECT name, execution_count FROM custom_actions
               WHERE project_id = $1 AND execution_count > 0
               ORDER BY execution_count DESC LIMIT 10""",
            pid,
        )

    # ── Compute KPIs ─────────────────────────────────────────────────────────
    n_conv = int(total_conv["n"]) if total_conv else 0
    n_handoffs = int(handoffs["n"]) if handoffs else 0
    n_prev_conv = int(prev_conv["n"]) if prev_conv else 0
    n_prev_handoffs = int(prev_handoffs["n"]) if prev_handoffs else 0

    deflection = round((1 - n_handoffs / max(n_conv, 1)) * 100, 1)
    prev_deflection = round((1 - n_prev_handoffs / max(n_prev_conv, 1)) * 100, 1)
    defl_trend = f"{deflection - prev_deflection:+.1f}%"

    deflected_count = max(n_conv - n_handoffs, 0)
    cost_savings = round(deflected_count * 5.0, 2)  # $5 per deflected ticket

    avg_ms = float(rt_row["avg_ms"]) if rt_row and rt_row["avg_ms"] else 0.0
    prev_ms = float(prev_rt_row["avg_ms"]) if prev_rt_row and prev_rt_row["avg_ms"] else 0.0
    rt_trend = (
        f"{round((avg_ms - prev_ms) / max(prev_ms, 1) * 100, 1):+.1f}%"
        if prev_ms else "N/A"
    )

    total_rated = int(sat_row["total_rated"]) if sat_row else 0
    positive = int(sat_row["positive"]) if sat_row else 0
    negative = int(sat_row["negative"]) if sat_row else 0
    sat_pct = round(positive / max(total_rated, 1) * 100, 1)
    prev_total_rated = int(prev_sat_row["total_rated"]) if prev_sat_row else 0
    prev_positive = int(prev_sat_row["positive"]) if prev_sat_row else 0
    prev_sat_pct = round(prev_positive / max(prev_total_rated, 1) * 100, 1)
    sat_trend = f"{sat_pct - prev_sat_pct:+.1f}%"

    # Resolution: sessions without a handoff and without negative satisfaction
    resolution = round((1 - n_handoffs / max(n_conv, 1)) * 100, 1)

    peak_hours = sorted(
        [{"hour": r["hour"], "queries": r["queries"]} for r in peak_rows],
        key=lambda x: x["hour"],
    )

    channel_breakdown: dict[str, dict] = {}
    for r in channel_rows:
        channel_breakdown[r["channel"]] = {
            "conversations": r["conversations"],
            "queries": r["queries"] or 0,
        }

    top_actions = []
    n_leads = int(leads_row["n"]) if leads_row else 0
    if n_handoffs:
        top_actions.append({"action": "escalate_to_human", "count": n_handoffs})
    if n_leads:
        top_actions.append({"action": "collect_user_info", "count": n_leads})
    for r in action_rows:
        top_actions.append({"action": r["name"], "count": r["execution_count"]})
    top_actions.sort(key=lambda x: x["count"], reverse=True)

    return {
        "period": {"start": start_d.isoformat(), "end": end_d.isoformat()},
        "deflection_rate": {
            "value": deflection,
            "description": "% of conversations resolved without human handoff",
            "trend": defl_trend,
        },
        "estimated_cost_savings": {
            "value": cost_savings,
            "currency": "usd",
            "description": "Estimated savings from AI-handled conversations",
            "calculation": f"{deflected_count} deflected × $5 avg ticket cost",
        },
        "avg_response_time_ms": {
            "value": round(avg_ms, 0),
            "trend": rt_trend,
        },
        "customer_satisfaction": {
            "positive_pct": sat_pct,
            "negative_pct": round(negative / max(total_rated, 1) * 100, 1),
            "total_ratings": total_rated,
            "trend": sat_trend,
        },
        "resolution_rate": {
            "value": resolution,
            "description": "% of conversations resolved without escalation",
        },
        "total_conversations": n_conv,
        "peak_hours": peak_hours,
        "channel_breakdown": channel_breakdown,
        "top_actions_triggered": top_actions[:10],
    }
