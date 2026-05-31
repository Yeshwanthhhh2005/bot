"""Admin: custom-plan negotiation tickets + real per-user plan overrides.

The admin reviews customer requests and applies changes that take effect
immediately on the customer's account (grant unlimited, set an exact query
count, set a custom price, switch to pay-as-you-go). Responses notify the
customer's dashboard bell.

Endpoints (admin-authenticated):
  GET  /api/admin/custom-plans                 list all requests + customer context
  POST /api/admin/custom-plans/{id}/respond    set status + response (+ notify)
  POST /api/admin/custom-plans/{id}/apply       apply a real plan override to the
                                                requester, set status + response, notify
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from server.admin_auth import AdminCaller, audit_log, require_roles
from server.database import get_pool
from server.usage import apply_plan_override

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/custom-plans", tags=["admin-custom-plans"])

Status = Literal["pending", "under_review", "offer_made", "accepted", "rejected", "closed"]


def _iso(v) -> Optional[str]:
    return v.isoformat() if isinstance(v, datetime) else (str(v) if v is not None else None)


_LIST_SELECT = """
SELECT r.id, r.user_id, r.request_type, r.message, r.requested_queries,
       r.status, r.admin_response, r.current_plan_id, r.current_remaining,
       r.created_at, r.updated_at,
       u.email,
       s.plan_id AS sub_plan_id, s.remaining_queries, s.total_queries_used,
       s.is_unlimited, s.custom_plan, s.custom_note, s.custom_monthly_inr_paise,
       s.payg_enabled, s.payg_balance_paise, s.payg_rate_paise_per_query,
       s.payg_queries_used, s.payg_charged_paise
FROM custom_plan_requests r
JOIN users u ON u.id = r.user_id
LEFT JOIN subscriptions s ON s.user_id = r.user_id
"""


def _shape(r) -> dict:
    return {
        "id": str(r["id"]),
        "user_id": str(r["user_id"]),
        "email": r["email"],
        "request_type": r["request_type"],
        "message": r["message"],
        "requested_queries": r["requested_queries"],
        "status": r["status"],
        "admin_response": r["admin_response"],
        "created_at": _iso(r["created_at"]),
        "updated_at": _iso(r["updated_at"]),
        # Live customer billing context so the admin can decide in one view.
        "customer": {
            "plan_id": r["sub_plan_id"] or "free",
            "remaining_queries": int(r["remaining_queries"] or 0),
            "total_queries_used": int(r["total_queries_used"] or 0),
            "is_unlimited": bool(r["is_unlimited"]),
            "custom_plan": bool(r["custom_plan"]),
            "custom_note": r["custom_note"],
            "custom_monthly_inr_paise": r["custom_monthly_inr_paise"],
            "payg_enabled": bool(r["payg_enabled"]),
            "payg_balance_paise": int(r["payg_balance_paise"] or 0),
            "payg_rate_paise_per_query": int(r["payg_rate_paise_per_query"] or 83),
            "payg_queries_used": int(r["payg_queries_used"] or 0),
            "payg_charged_paise": int(r["payg_charged_paise"] or 0),
        },
    }


@router.get("")
async def list_requests(
    _caller: AdminCaller = Depends(require_roles("super_admin", "finance_admin", "support_admin")),
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
) -> dict:
    where = "WHERE r.status = $1" if status else ""
    params: list = [status] if status else []
    params.append(limit)
    sql = f"{_LIST_SELECT} {where} ORDER BY r.created_at DESC LIMIT ${len(params)}"
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(sql, *params)
    return {"requests": [_shape(r) for r in rows]}


async def _notify(pool, user_id, title: str, description: str) -> None:
    try:
        from server.notifications import create_notification
        await create_notification(
            pool, user_id=user_id, category="billing", severity="info",
            title=title, description=description, link="/app/pricing",
            metadata={}, dedupe_key=None,
        )
    except Exception:
        logger.exception("custom-plan notify failed for %s", user_id)


async def _fetch(conn, request_id: UUID):
    return await conn.fetchrow("SELECT * FROM custom_plan_requests WHERE id = $1", request_id)


class RespondIn(BaseModel):
    status: Status
    admin_response: str = Field(..., min_length=1, max_length=4000)


@router.post("/{request_id}/respond")
async def respond(
    request_id: UUID,
    body: RespondIn,
    caller: AdminCaller = Depends(require_roles("super_admin", "finance_admin", "support_admin")),
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """UPDATE custom_plan_requests
                  SET status = $1, admin_response = $2, admin_id = $3, updated_at = now()
                WHERE id = $4 RETURNING user_id""",
            body.status, body.admin_response, getattr(caller, "id", None), request_id,
        )
        if not row:
            raise HTTPException(404, detail="Request not found")
    await _notify(pool, row["user_id"], "Update on your custom-plan request", body.admin_response)
    await audit_log(caller, action=f"Custom-plan response ({body.status})",
                    target_type="custom_plan", target_id=str(request_id), target_label="")
    return {"ok": True}


class ApplyIn(BaseModel):
    # Any subset — only provided fields are changed on the customer's account.
    is_unlimited: Optional[bool] = None
    set_queries: Optional[int] = Field(default=None, ge=0, le=100_000_000)
    custom_monthly_inr_paise: Optional[int] = Field(default=None, ge=0)
    custom_note: Optional[str] = Field(default=None, max_length=200)
    payg_enabled: Optional[bool] = None
    payg_rate_paise_per_query: Optional[int] = Field(default=None, ge=1, le=100000)
    admin_response: str = Field(..., min_length=1, max_length=4000)
    status: Status = "offer_made"


@router.post("/{request_id}/apply")
async def apply(
    request_id: UUID,
    body: ApplyIn,
    caller: AdminCaller = Depends(require_roles("super_admin", "finance_admin")),
) -> dict:
    """Apply a REAL plan change to the requester, then update + notify the ticket."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        req = await _fetch(conn, request_id)
        if not req:
            raise HTTPException(404, detail="Request not found")
        user_id = req["user_id"]

    # Real, immediate account change.
    await apply_plan_override(
        pool, user_id,
        is_unlimited=body.is_unlimited,
        set_queries=body.set_queries,
        custom_monthly_inr_paise=body.custom_monthly_inr_paise,
        custom_note=body.custom_note,
        payg_enabled=body.payg_enabled,
        payg_rate_paise_per_query=body.payg_rate_paise_per_query,
    )

    async with pool.acquire() as conn:
        await conn.execute(
            """UPDATE custom_plan_requests
                  SET status = $1, admin_response = $2, admin_id = $3, updated_at = now()
                WHERE id = $4""",
            body.status, body.admin_response, getattr(caller, "id", None), request_id,
        )
    await _notify(pool, user_id, "Your plan has been updated", body.admin_response)
    await audit_log(caller, action="Applied custom plan override",
                    target_type="custom_plan", target_id=str(request_id), target_label=str(user_id))
    return {"ok": True}
