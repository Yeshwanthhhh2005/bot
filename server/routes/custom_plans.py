"""Custom-plan negotiation tickets — customer side.

A customer raises a request when the fixed tiers don't fit (needs more queries,
cost concern, wants pay-as-you-go, or anything else). The admin reviews it in
the admin console, responds, and applies real changes to the account. The
customer tracks status + sees the admin's response here, just like a support
ticket. Admin responses fire a dashboard notification (see
server/routes/admin/custom_plans.py).

Endpoints (authenticated):
  POST /api/custom-plans            create a request
  GET  /api/custom-plans            list the current user's requests (newest first)
  POST /api/custom-plans/{id}/accept  accept an admin offer (offer_made -> accepted)
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from server.auth import TokenData, get_current_user
from server.database import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/custom-plans", tags=["custom-plans"])

RequestType = Literal["more_queries", "cost_concern", "pay_as_you_go", "other"]


def _iso(v) -> Optional[str]:
    return v.isoformat() if isinstance(v, datetime) else (str(v) if v is not None else None)


def _shape(r) -> dict:
    return {
        "id": str(r["id"]),
        "request_type": r["request_type"],
        "message": r["message"],
        "requested_queries": r["requested_queries"],
        "status": r["status"],
        "admin_response": r["admin_response"],
        "current_plan_id": r["current_plan_id"],
        "current_remaining": r["current_remaining"],
        "created_at": _iso(r["created_at"]),
        "updated_at": _iso(r["updated_at"]),
    }


class CreateRequest(BaseModel):
    request_type: RequestType
    message: str = Field(..., min_length=10, max_length=4000)
    requested_queries: Optional[int] = Field(default=None, ge=0, le=100_000_000)


@router.post("")
async def create_request(
    body: CreateRequest,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    async with pool.acquire() as conn:
        # Snapshot the user's current plan + balance so the admin sees context.
        sub = await conn.fetchrow(
            "SELECT plan_id, remaining_queries FROM subscriptions WHERE user_id = $1",
            current_user.user_id,
        )
        # Don't let a customer pile up duplicate open tickets.
        open_count = await conn.fetchval(
            """SELECT count(*) FROM custom_plan_requests
               WHERE user_id = $1 AND status IN ('pending','under_review','offer_made')""",
            current_user.user_id,
        )
        if int(open_count or 0) >= 3:
            raise HTTPException(429, detail="You already have open custom-plan requests. Please wait for a response.")
        row = await conn.fetchrow(
            """INSERT INTO custom_plan_requests
                   (user_id, request_type, message, requested_queries,
                    current_plan_id, current_remaining)
               VALUES ($1, $2, $3, $4, $5, $6)
               RETURNING *""",
            current_user.user_id, body.request_type, body.message,
            body.requested_queries,
            sub["plan_id"] if sub else "free",
            int(sub["remaining_queries"]) if sub else 0,
        )
    return _shape(row)


@router.get("")
async def list_requests(current_user: TokenData = Depends(get_current_user)) -> dict:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT * FROM custom_plan_requests
               WHERE user_id = $1 ORDER BY created_at DESC LIMIT 50""",
            current_user.user_id,
        )
    return {"requests": [_shape(r) for r in rows]}


@router.post("/{request_id}/accept")
async def accept_offer(
    request_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Customer accepts an admin offer. Only valid from 'offer_made'."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """UPDATE custom_plan_requests
                  SET status = 'accepted', updated_at = now()
                WHERE id = $1 AND user_id = $2 AND status = 'offer_made'
            RETURNING *""",
            request_id, current_user.user_id,
        )
    if not row:
        raise HTTPException(409, detail="No pending offer to accept on this request.")
    return _shape(row)
