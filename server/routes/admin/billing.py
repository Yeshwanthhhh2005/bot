"""Admin: subscriptions, revenue, transactions, plan editing."""
from __future__ import annotations

import logging
from datetime import datetime, date as _date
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
    """Every plan with its INR (Razorpay) + USD price, discount, and the live
    effective price the customer actually pays. Prices/discounts shown here are
    durable — the boot seed no longer overwrites them."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, name, queries_included, price_usd_cents, price_inr_paise,
                      discount_percent, discount_label, discount_until, is_one_time, is_addon,
                      active, sort_order
               FROM   plans
               ORDER  BY sort_order ASC NULLS LAST, name"""
        )
    from datetime import date
    today = date.today()
    out = []
    for r in rows:
        disc = min(max(int(r["discount_percent"] or 0), 0), 100)
        until = r["discount_until"]
        expired = until is not None and until < today
        active_disc = 0 if expired else disc
        inr_paise = int(r["price_inr_paise"] or 0)
        eff_paise = int(round(inr_paise * (100 - active_disc) / 100.0)) if active_disc > 0 else inr_paise
        out.append({
            "id": r["id"],
            "name": r["name"],
            "queries_included": int(r["queries_included"] or 0),
            "price_inr": round(inr_paise / 100.0, 2),
            "price_usd": round(float(r["price_usd_cents"] or 0) / 100.0, 2),
            "discount_percent": disc,
            "discount_label": r["discount_label"],
            "discount_until": until.isoformat() if until else None,
            "discount_expired": expired,
            "effective_price_inr": round(eff_paise / 100.0, 2),
            "is_one_time": bool(r["is_one_time"]),
            "is_addon": bool(r["is_addon"]),
            "is_active": bool(r["active"]),
        })
    return {"plans": out}


class PlanPatch(BaseModel):
    price_inr: Optional[float] = Field(default=None, ge=0, le=1_000_000)
    price_usd: Optional[float] = Field(default=None, ge=0, le=100_000)
    discount_percent: Optional[int] = Field(default=None, ge=0, le=100)
    discount_label: Optional[str] = Field(default=None, max_length=120)
    # ISO date (YYYY-MM-DD) the discount runs through (inclusive); "" clears it.
    discount_until: Optional[str] = Field(default=None, max_length=20)
    queries_included: Optional[int] = Field(default=None, ge=0, le=10_000_000)
    is_active: Optional[bool] = None


@router.patch("/plans/{plan_id}")
async def update_plan(
    plan_id: str,
    body: PlanPatch,
    caller: AdminCaller = Depends(require_roles("finance_admin", "super_admin")),
) -> dict:
    sets = []
    params: list = []
    pricing_changed = False  # INR price or discount → recurring Razorpay plan is stale

    if body.price_inr is not None:
        params.append(int(round(body.price_inr * 100)))
        sets.append(f"price_inr_paise = ${len(params)}")
        pricing_changed = True
    if body.price_usd is not None:
        params.append(int(round(body.price_usd * 100)))
        sets.append(f"price_usd_cents = ${len(params)}")
    if body.discount_percent is not None:
        params.append(int(body.discount_percent))
        sets.append(f"discount_percent = ${len(params)}")
        pricing_changed = True
    if body.discount_label is not None:
        params.append(body.discount_label.strip() or None)
        sets.append(f"discount_label = ${len(params)}")
    if body.discount_until is not None:
        _raw = body.discount_until.strip()
        _until = None
        if _raw:
            try:
                _until = _date.fromisoformat(_raw)
            except ValueError:
                raise HTTPException(400, "discount_until must be YYYY-MM-DD")
        params.append(_until)
        sets.append(f"discount_until = ${len(params)}::date")
        pricing_changed = True
    if body.queries_included is not None:
        params.append(body.queries_included)
        sets.append(f"queries_included = ${len(params)}")
    if body.is_active is not None:
        params.append(body.is_active)
        sets.append(f"active = ${len(params)}")

    if not sets:
        raise HTTPException(400, "Nothing to update")

    # Razorpay subscription plans are immutable. Clearing the cached id + amount
    # forces the next subscriber's checkout to mint a fresh plan at the new price.
    # (_ensure_razorpay_plan also self-heals via the amount check, so this is the
    # belt to that suspenders — an immediate reset the instant pricing changes.)
    if pricing_changed:
        sets.append("razorpay_plan_id = NULL")
        sets.append("razorpay_plan_amount_paise = NULL")

    params.append(plan_id)
    sql = f"UPDATE plans SET {', '.join(sets)} WHERE id = ${len(params)} RETURNING name"

    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(sql, *params)
    if not row:
        raise HTTPException(404, "Plan not found")

    await audit_log(
        caller,
        action="Updated plan pricing",
        target_type="plan",
        target_id=plan_id,
        target_label=row["name"],
        detail=body.model_dump_json(exclude_none=True),
    )
    return {"ok": True}
