"""Admin Overview metrics + cross-platform analytics bundle."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends

from server.admin_auth import AdminCaller, get_admin_caller
from server.database import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["admin-overview"])


@router.get("/overview")
async def overview(_caller: AdminCaller = Depends(get_admin_caller)) -> dict:
    """High-level metrics used by the Overview / Home dashboard."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        # Aggregate every metric in one round-trip to keep the dashboard snappy.
        row = await conn.fetchrow(
            """
            WITH
              user_counts AS (
                SELECT
                  count(*) AS total_users,
                  count(*) FILTER (WHERE created_at >= now() - interval '1 day')   AS signups_today,
                  count(*) FILTER (WHERE created_at >= now() - interval '7 days')  AS signups_week,
                  count(*) FILTER (WHERE created_at >= now() - interval '30 days') AS signups_month
                FROM users
                WHERE admin_role IS NULL
              ),
              active_window AS (
                SELECT
                  count(DISTINCT s.project_id) FILTER (WHERE s.updated_at >= now() - interval '1 day')   AS dau,
                  count(DISTINCT s.project_id) FILTER (WHERE s.updated_at >= now() - interval '7 days')  AS wau,
                  count(DISTINCT s.project_id) FILTER (WHERE s.updated_at >= now() - interval '30 days') AS mau
                FROM chat_sessions s
              ),
              queries_agg AS (
                SELECT
                  coalesce(sum(total_queries_used), 0)::bigint AS queries_total
                FROM subscriptions
              ),
              queries_month AS (
                SELECT count(*)::bigint AS qmonth
                FROM   messages
                WHERE  role = 'user' AND created_at >= now() - interval '30 days'
              ),
              revenue AS (
                SELECT
                  coalesce(sum(amount_paid)        FILTER (WHERE status = 'success'), 0)::bigint AS rev_total_cents,
                  coalesce(sum(amount_paid)        FILTER (WHERE status = 'success'
                                                          AND date_trunc('month', created_at) = date_trunc('month', now())), 0)::bigint AS rev_month_cents,
                  coalesce(sum(amount_paid)        FILTER (WHERE status = 'success'
                                                          AND date_trunc('month', created_at) = date_trunc('month', now() - interval '1 month')), 0)::bigint AS rev_prev_month_cents
                FROM transactions
              ),
              subs AS (
                SELECT count(*) AS active_subs
                FROM   subscriptions
                WHERE  remaining_queries > 0 AND coalesce(plan_id,'free') <> 'free'
              ),
              tickets AS (
                SELECT
                  count(*) FILTER (WHERE status = 'open')        AS open_complaints,
                  count(*) FILTER (WHERE status = 'in_progress') AS pending_complaints
                FROM   complaints
              ),
              rating AS (
                SELECT coalesce(avg(rating), 0)::numeric(3,2) AS avg_rating
                FROM   reviews
              )
            SELECT * FROM user_counts, active_window, queries_agg, queries_month,
                          revenue, subs, tickets, rating
            """
        )

    rev_total = float(row["rev_total_cents"]) / 100.0
    rev_month = float(row["rev_month_cents"]) / 100.0
    rev_prev = float(row["rev_prev_month_cents"]) / 100.0

    return {
        "total_users": int(row["total_users"]),
        "dau": int(row["dau"]),
        "wau": int(row["wau"]),
        "mau": int(row["mau"]),
        "signups_today": int(row["signups_today"]),
        "signups_week": int(row["signups_week"]),
        "signups_month": int(row["signups_month"]),
        "queries_total": int(row["queries_total"]),
        "queries_month": int(row["qmonth"]),
        "revenue_total": rev_total,
        "revenue_month": rev_month,
        "revenue_prev_month": rev_prev,
        "active_subscriptions": int(row["active_subs"]),
        "open_complaints": int(row["open_complaints"]),
        "pending_complaints": int(row["pending_complaints"]),
        "avg_rating": float(row["avg_rating"]),
    }


@router.get("/analytics")
async def analytics(_caller: AdminCaller = Depends(get_admin_caller)) -> dict:
    """Return the analytics bundle consumed by both the Overview and the
    dedicated Analytics page.

    All time series are returned in chronological order, oldest first.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        # ── user growth (last 60 days, cumulative) ────────────────────────
        ug_rows = await conn.fetch(
            """
            WITH days AS (
              SELECT generate_series(
                date_trunc('day', now() - interval '59 days'),
                date_trunc('day', now()),
                '1 day'
              )::date AS d
            )
            SELECT d::text AS date,
                   (SELECT count(*) FROM users u
                    WHERE u.admin_role IS NULL AND u.created_at::date <= days.d)::int AS value
            FROM   days
            ORDER  BY d
            """
        )

        # ── revenue trend (last 30 days, daily sum in USD) ────────────────
        rev_rows = await conn.fetch(
            """
            WITH days AS (
              SELECT generate_series(
                date_trunc('day', now() - interval '29 days'),
                date_trunc('day', now()),
                '1 day'
              )::date AS d
            )
            SELECT d::text AS date,
                   coalesce((
                     SELECT sum(amount_paid)::bigint
                     FROM   transactions
                     WHERE  status = 'success' AND created_at::date = days.d
                   ), 0) AS value_cents
            FROM   days
            ORDER  BY d
            """
        )
        revenue_trend = [
            {"date": r["date"], "value": round(float(r["value_cents"] or 0) / 100.0, 2)}
            for r in rev_rows
        ]

        # ── query volume (last 30 days, daily user messages) ──────────────
        qv_rows = await conn.fetch(
            """
            WITH days AS (
              SELECT generate_series(
                date_trunc('day', now() - interval '29 days'),
                date_trunc('day', now()),
                '1 day'
              )::date AS d
            )
            SELECT d::text AS date,
                   coalesce((
                     SELECT count(*)::int
                     FROM   messages m
                     WHERE  m.role = 'user' AND m.created_at::date = days.d
                   ), 0) AS value
            FROM   days
            ORDER  BY d
            """
        )

        # ── signups trend (last 30 days) ──────────────────────────────────
        su_rows = await conn.fetch(
            """
            WITH days AS (
              SELECT generate_series(
                date_trunc('day', now() - interval '29 days'),
                date_trunc('day', now()),
                '1 day'
              )::date AS d
            )
            SELECT d::text AS date,
                   coalesce((
                     SELECT count(*)::int FROM users u
                     WHERE  u.admin_role IS NULL AND u.created_at::date = days.d
                   ), 0) AS value
            FROM   days
            ORDER  BY d
            """
        )

        # ── plan distribution ─────────────────────────────────────────────
        # The correlated revenue lookup is split out into a CTE so the
        # subquery doesn't need to reference grouped columns.
        plan_rows = await conn.fetch(
            """
            WITH user_plan AS (
              SELECT coalesce(s.plan_id, 'free') AS plan
              FROM   users u
              LEFT   JOIN subscriptions s ON s.user_id = u.id
              WHERE  u.admin_role IS NULL
            ),
            plan_revenue AS (
              SELECT plan_id, sum(amount_paid)::bigint AS revenue_cents
              FROM   transactions
              WHERE  status = 'success'
              GROUP  BY plan_id
            )
            SELECT
              up.plan                       AS plan,
              count(*)::int                 AS users,
              coalesce(pr.revenue_cents, 0) AS revenue_cents
            FROM   user_plan up
            LEFT   JOIN plan_revenue pr ON pr.plan_id = up.plan
            GROUP  BY up.plan, pr.revenue_cents
            ORDER  BY users DESC
            """
        )
        plan_distribution = [
            {
                "plan": r["plan"],
                "users": int(r["users"]),
                "revenue": round(float(r["revenue_cents"] or 0) / 100.0, 2),
            }
            for r in plan_rows
        ]

        # ── avg queries / day / month ─────────────────────────────────────
        avg = await conn.fetchrow(
            """
            WITH base AS (
              SELECT count(*)::float / nullif((SELECT count(*) FROM users WHERE admin_role IS NULL), 0) AS per_user
              FROM messages
              WHERE role = 'user' AND created_at >= now() - interval '30 days'
            )
            SELECT
              coalesce((SELECT per_user / 30.0 FROM base), 0)::float AS per_day,
              coalesce((SELECT per_user FROM base), 0)::float        AS per_month
            """
        )

        # ── peak hours (queries grouped by UTC hour, last 7 days) ─────────
        peak_rows = await conn.fetch(
            """
            SELECT extract(hour FROM created_at)::int AS hour, count(*)::int AS queries
            FROM   messages
            WHERE  role = 'user' AND created_at >= now() - interval '7 days'
            GROUP  BY hour
            ORDER  BY hour
            """
        )
        peak = {int(r["hour"]): int(r["queries"]) for r in peak_rows}
        peak_hours = [{"hour": h, "queries": peak.get(h, 0)} for h in range(24)]

        # ── top users ─────────────────────────────────────────────────────
        top_rows = await conn.fetch(
            """
            SELECT u.id AS user_id,
                   coalesce(p.name, u.email) AS business_name,
                   coalesce(s.total_queries_used, 0)::int AS queries
            FROM   users u
            LEFT   JOIN subscriptions s ON s.user_id = u.id
            LEFT   JOIN LATERAL (
              SELECT name FROM projects p WHERE p.user_id = u.id
              ORDER BY created_at ASC LIMIT 1
            ) p ON TRUE
            WHERE  u.admin_role IS NULL
            ORDER  BY queries DESC
            LIMIT  8
            """
        )
        top_users = [
            {"user_id": str(r["user_id"]), "business_name": r["business_name"], "queries": int(r["queries"])}
            for r in top_rows
        ]

        # ── bot performance (avg response time + handoff rate) ────────────
        perf = await conn.fetchrow(
            """
            SELECT
              coalesce(avg(response_time_ms), 0)::float AS avg_ms,
              count(*) FILTER (WHERE satisfaction = -1)::float
                / nullif(count(*)::float, 0) * 100.0     AS handoff_rate
            FROM   messages
            WHERE  role = 'assistant' AND created_at >= now() - interval '7 days'
            """
        )
        bot_avg = float(perf["avg_ms"] or 0)
        handoff_rate = float(perf["handoff_rate"] or 0)

        # ── geographic / device — not tracked in DB; return empty so the
        #    UI shows "—" instead of fake numbers ───────────────────────────
        geo: list[dict] = []
        devices: list[dict] = []

        # ── retention (cohort-style approximation) ────────────────────────
        ret = await conn.fetchrow(
            """
            WITH cohort AS (
              SELECT id, created_at
              FROM   users
              WHERE  admin_role IS NULL
                 AND created_at < now() - interval '30 days'
                 AND created_at > now() - interval '90 days'
            ),
            activity AS (
              SELECT c.id,
                     EXISTS (
                       SELECT 1 FROM chat_sessions s
                       JOIN projects p ON p.id = s.project_id
                       WHERE p.user_id = c.id
                         AND s.updated_at BETWEEN c.created_at + interval '6 days'
                                              AND c.created_at + interval '8 days'
                     ) AS d7,
                     EXISTS (
                       SELECT 1 FROM chat_sessions s
                       JOIN projects p ON p.id = s.project_id
                       WHERE p.user_id = c.id
                         AND s.updated_at BETWEEN c.created_at + interval '29 days'
                                              AND c.created_at + interval '31 days'
                     ) AS d30
              FROM cohort c
            )
            SELECT
              coalesce(avg(d7::int)  * 100.0, 0)::float AS d7,
              coalesce(avg(d30::int) * 100.0, 0)::float AS d30
            FROM activity
            """
        )

    # ── feature usage / top topics — placeholders for future analytics layer.
    # We deliberately don't fabricate numbers; surface real data only when we have it.
    return {
        "user_growth": [dict(r) for r in ug_rows],
        "revenue_trend": revenue_trend,
        "query_volume": [dict(r) for r in qv_rows],
        "signups_trend": [dict(r) for r in su_rows],
        "plan_distribution": plan_distribution,
        "avg_queries_per_user_day": round(float(avg["per_day"]), 1),
        "avg_queries_per_user_month": round(float(avg["per_month"]), 1),
        "peak_hours": peak_hours,
        "top_users": top_users,
        "bot_avg_response_ms": int(bot_avg),
        "handoff_rate_pct": round(handoff_rate, 1),
        "top_topics": [],
        # No thumbs up/down is captured yet, so return null and let the UI show
        # "—" rather than a misleading 0% (which reads like zero satisfaction).
        "bot_satisfaction_pct": None,
        "feature_usage": [],
        "geo_breakdown": geo,
        "device_breakdown": devices,
        "retention_day7": round(float(ret["d7"]), 1) if ret else 0.0,
        "retention_day30": round(float(ret["d30"]), 1) if ret else 0.0,
        "churn_reasons": [],
    }
