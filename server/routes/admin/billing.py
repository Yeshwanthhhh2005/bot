"""Admin: subscriptions, revenue, transactions, plan editing."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from server.admin_auth import (
    AdminCaller,
    audit_log,
    get_admin_caller,
    require_roles,
)
from server.database import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/billing", tags=["admin-billing"])


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v)


# ── transactions ──────────────────────────────────────────────────────────────


@router.get("/transactions")
async def list_transactions(
    _caller: AdminCaller = Depends(require_roles("finance_admin", "support_admin", "analytics_admin")),
    plan: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    from_: Optional[str] = Query(default=None, alias="from"),
    to: Optional[str] = Query(default=None),
    limit: int = Query(default=200, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
) -> dict:
    where = ["1=1"]
    params: list = []
    if plan:
        params.append(plan)
        where.append(f"t.plan_id = ${len(params)}")
    if q:
        params.append(f"%{q}%")
        where.append(f"(coalesce(pr.name, u.email) ILIKE ${len(params)} OR t.id::text ILIKE ${len(params)})")
    if from_:
        params.append(from_)
        where.append(f"t.created_at >= ${len(params)}::timestamptz")
    if to:
        params.append(to)
        where.append(f"t.created_at <= (${len(params)}::date + interval '1 day')")

    where_sql = " AND ".join(where)
    params.append(limit)
    params.append(offset)
    sql = f"""
    SELECT t.id, t.user_id, t.plan_id, t.plan_name, t.amount_paid,
           t.currency, t.queries_added, t.payment_gateway, t.payment_id,
           t.status, t.created_at,
           u.email,
           coalesce(pr.name, u.email) AS business_name
    FROM   transactions t
    LEFT   JOIN users u ON u.id = t.user_id
    LEFT   JOIN LATERAL (
      SELECT name FROM projects p WHERE p.user_id = t.user_id
      ORDER BY created_at ASC LIMIT 1
    ) pr ON TRUE
    WHERE  {where_sql}
    ORDER  BY t.created_at DESC
    LIMIT  ${len(params) - 1} OFFSET ${len(params)}
    """
    count_sql = f"""
    SELECT count(*)::int
    FROM   transactions t
    LEFT   JOIN users u ON u.id = t.user_id
    LEFT   JOIN LATERAL (
      SELECT name FROM projects p WHERE p.user_id = t.user_id
      ORDER BY created_at ASC LIMIT 1
    ) pr ON TRUE
    WHERE  {where_sql}
    """

    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(sql, *params)
        total = await conn.fetchval(count_sql, *params[:-2])

    def _tx_status(s: str) -> str:
        # Map server's 4-state status to the FE's vocabulary
        return {"success": "settled", "pending": "pending", "failed": "failed", "refunded": "refunded"}.get(s, s)

    return {
        "transactions": [
            {
                "id": str(r["id"]),
                "user_id": str(r["user_id"]) if r["user_id"] else "",
                "business_name": r["business_name"] or r["email"] or "—",
                "plan": r["plan_id"],
                "amount_usd": round(float(r["amount_paid"]) / 100.0, 2) if r["currency"] == "USD"
                                else round(float(r["amount_paid"]) / 100.0, 2),
                "gateway": r["payment_gateway"],
                "status": _tx_status(r["status"]),
                "created_at": _iso(r["created_at"]),
            }
            for r in rows
        ],
        "total": int(total or 0),
    }


# ── plans ─────────────────────────────────────────────────────────────────────


@router.get("/plans")
async def list_plans(
    _caller: AdminCaller = Depends(get_admin_caller),
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, name, queries_included, price_usd_cents,
                      is_one_time, active, allow_handoff, allow_remove_branding,
                      allow_agentic
               FROM   plans
               WHERE  active = TRUE OR id IN ('growth','scale','enterprise')
               ORDER  BY sort_order ASC NULLS LAST, name"""
        )
    features_by_plan = {
        "free": ["1 bot", "Basic training"],
        "starter": ["3 bots", "Email handoff"],
        "basic": ["5 bots", "Slack handoff"],
        "standard": ["10 bots", "Custom branding"],
        "pro": ["25 bots", "Advanced agentic"],
        "business": ["Unlimited bots", "GPT-5", "Priority support"],
    }
    return {
        "plans": [
            {
                "id": r["id"],
                "name": r["name"],
                "queries_included": int(r["queries_included"] or 0),
                "price_usd": round(float(r["price_usd_cents"] or 0) / 100.0, 2),
                "is_one_time": bool(r["is_one_time"]),
                "is_active": bool(r["active"]),
                "features": features_by_plan.get(r["id"], []),
            }
            for r in rows
        ]
    }


class PlanPatch(BaseModel):
    price_usd: Optional[float] = Field(default=None, ge=0, le=10_000)
    queries_included: Optional[int] = Field(default=None, ge=0, le=10_000_000)
    is_active: Optional[bool] = None


@router.patch("/plans/{plan_id}")
async def update_plan(
    plan_id: str,
    body: PlanPatch,
    caller: AdminCaller = Depends(require_roles("finance_admin")),
) -> dict:
    sets = []
    params: list = []
    if body.price_usd is not None:
        params.append(int(round(body.price_usd * 100)))
        sets.append(f"price_usd_cents = ${len(params)}")
    if body.queries_included is not None:
        params.append(body.queries_included)
        sets.append(f"queries_included = ${len(params)}")
    if body.is_active is not None:
        params.append(body.is_active)
        sets.append(f"active = ${len(params)}")

    if not sets:
        raise HTTPException(400, "Nothing to update")

    params.append(plan_id)
    sql = f"UPDATE plans SET {', '.join(sets)} WHERE id = ${len(params)} RETURNING name"

    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(sql, *params)
    if not row:
        raise HTTPException(404, "Plan not found")

    await audit_log(
        caller,
        action="Updated plan",
        target_type="plan",
        target_id=plan_id,
        target_label=row["name"],
        detail=body.model_dump_json(exclude_none=True),
    )
    return {"ok": True}
