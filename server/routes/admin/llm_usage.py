"""Admin: LLM cost & token usage, aggregated from our own per-turn telemetry.

Every RAG and agentic turn writes a `queries` row with prompt/completion/cached
tokens and the USD cost (migration 022); agentic turns route their cost into the
same row, so `queries` is the single source of truth — summing it never
double-counts. Cost is real OpenAI USD spend, shown in $ (billing is INR, but
the model bill is genuinely in dollars).

There is no official OpenAI API for account balance, so the frontend links out
to the OpenAI usage dashboard for that. This endpoint covers cost + tokens with
per-customer / per-project / per-tier breakdowns OpenAI can't give.

  GET /api/admin/llm-usage  -> totals (today/month/all-time), 30-day trend,
                               by-customer, by-project, by-tier
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends

from server.admin_auth import AdminCaller, require_roles
from server.database import get_pool

router = APIRouter(prefix="/api/admin/llm-usage", tags=["admin-llm-usage"])


def _iso(v) -> Optional[str]:
    return v.isoformat() if isinstance(v, datetime) else (str(v) if v is not None else None)


@router.get("")
async def llm_usage(
    _caller: AdminCaller = Depends(require_roles("super_admin", "finance_admin", "analytics_admin")),
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        # Totals across three windows in one pass.
        totals = await conn.fetchrow(
            """
            SELECT
              COALESCE(SUM(cost_usd) FILTER (WHERE created_at >= date_trunc('day', now())), 0)   AS today_cost,
              COALESCE(SUM(COALESCE(prompt_tokens,0)+COALESCE(completion_tokens,0)) FILTER (WHERE created_at >= date_trunc('day', now())), 0) AS today_tokens,
              COUNT(*) FILTER (WHERE created_at >= date_trunc('day', now()))                       AS today_q,
              COALESCE(SUM(cost_usd) FILTER (WHERE created_at >= date_trunc('month', now())), 0) AS month_cost,
              COALESCE(SUM(COALESCE(prompt_tokens,0)+COALESCE(completion_tokens,0)) FILTER (WHERE created_at >= date_trunc('month', now())), 0) AS month_tokens,
              COUNT(*) FILTER (WHERE created_at >= date_trunc('month', now()))                     AS month_q,
              COALESCE(SUM(cost_usd), 0)                                                           AS all_cost,
              COALESCE(SUM(COALESCE(prompt_tokens,0)+COALESCE(completion_tokens,0)), 0)            AS all_tokens,
              COUNT(*)                                                                             AS all_q
            FROM queries
            """
        )
        daily = await conn.fetch(
            """
            SELECT date_trunc('day', created_at)::date AS day,
                   COALESCE(SUM(cost_usd),0) AS cost,
                   COALESCE(SUM(COALESCE(prompt_tokens,0)+COALESCE(completion_tokens,0)),0) AS tokens,
                   COUNT(*) AS queries
            FROM queries
            WHERE created_at >= now() - interval '30 days'
            GROUP BY day ORDER BY day
            """
        )
        by_customer = await conn.fetch(
            """
            SELECT u.email,
                   COALESCE(SUM(q.cost_usd),0) AS cost,
                   COALESCE(SUM(COALESCE(q.prompt_tokens,0)+COALESCE(q.completion_tokens,0)),0) AS tokens,
                   COUNT(*) AS queries
            FROM queries q
            JOIN projects p ON p.id = q.project_id
            JOIN users u ON u.id = p.user_id
            GROUP BY u.email
            ORDER BY cost DESC
            LIMIT 25
            """
        )
        by_project = await conn.fetch(
            """
            SELECT p.name AS project, u.email,
                   COALESCE(SUM(q.cost_usd),0) AS cost,
                   COALESCE(SUM(COALESCE(q.prompt_tokens,0)+COALESCE(q.completion_tokens,0)),0) AS tokens,
                   COUNT(*) AS queries
            FROM queries q
            JOIN projects p ON p.id = q.project_id
            JOIN users u ON u.id = p.user_id
            GROUP BY p.id, p.name, u.email
            ORDER BY cost DESC
            LIMIT 25
            """
        )
        # Cost on queries whose project was deleted (project_id set NULL) can't
        # be tied to a customer, but it IS in the totals — surface it as one row
        # so the project breakdown reconciles with the totals instead of looking
        # empty while the total is non-zero.
        orphan = await conn.fetchrow(
            """
            SELECT COALESCE(SUM(cost_usd),0) AS cost,
                   COALESCE(SUM(COALESCE(prompt_tokens,0)+COALESCE(completion_tokens,0)),0) AS tokens,
                   COUNT(*) AS queries
            FROM queries WHERE project_id IS NULL AND cost_usd > 0
            """
        )
        by_tier = await conn.fetch(
            """
            SELECT COALESCE(tier,'unknown') AS tier,
                   COUNT(*) AS queries,
                   COALESCE(SUM(cost_usd),0) AS total_cost,
                   COALESCE(AVG(cost_usd),0) AS avg_cost
            FROM queries
            GROUP BY COALESCE(tier,'unknown')
            ORDER BY total_cost DESC
            """
        )

    def win(prefix: str) -> dict:
        return {
            "cost_usd": float(totals[f"{prefix}_cost"] or 0),
            "tokens": int(totals[f"{prefix}_tokens"] or 0),
            "queries": int(totals[f"{prefix}_q"] or 0),
        }

    projects_out = [
        {"project": r["project"] or "—", "email": r["email"],
         "cost_usd": float(r["cost"] or 0), "tokens": int(r["tokens"] or 0),
         "queries": int(r["queries"] or 0)}
        for r in by_project
    ]
    # Prepend the unattributed (deleted-project) bucket when it has spend.
    if orphan and float(orphan["cost"] or 0) > 0:
        projects_out.insert(0, {
            "project": "(deleted projects — unattributed)", "email": "—",
            "cost_usd": float(orphan["cost"] or 0), "tokens": int(orphan["tokens"] or 0),
            "queries": int(orphan["queries"] or 0),
        })

    return {
        "totals": {"today": win("today"), "month": win("month"), "all_time": win("all")},
        "daily": [
            {"day": _iso(r["day"]), "cost_usd": float(r["cost"] or 0),
             "tokens": int(r["tokens"] or 0), "queries": int(r["queries"] or 0)}
            for r in daily
        ],
        "by_customer": [
            {"email": r["email"], "cost_usd": float(r["cost"] or 0),
             "tokens": int(r["tokens"] or 0), "queries": int(r["queries"] or 0)}
            for r in by_customer
        ],
        "by_project": projects_out,
        "by_tier": [
            {"tier": r["tier"], "queries": int(r["queries"] or 0),
             "total_cost_usd": float(r["total_cost"] or 0),
             "avg_cost_usd": float(r["avg_cost"] or 0)}
            for r in by_tier
        ],
    }
