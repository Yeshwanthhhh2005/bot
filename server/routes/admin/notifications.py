"""Admin: broadcast notification composer + history.

Broadcasts are stored in ``admin_broadcasts`` (one row per composed message).
At send time, we fan out a per-user row into the existing ``notifications``
table (the user-dashboard bell) so users actually see it.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Literal, Optional, Union
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from server.admin_auth import (
    AdminCaller,
    audit_log,
    get_admin_caller,
    require_roles,
)
from server.database import get_pool

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin/notifications", tags=["admin-notifications"])


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v)


# ── audience shapes ───────────────────────────────────────────────────────────


class AudAll(BaseModel):
    kind: Literal["all"]


class AudUsers(BaseModel):
    kind: Literal["users"]
    user_ids: list[UUID] = Field(default_factory=list)


class AudPlan(BaseModel):
    kind: Literal["plan"]
    plans: list[str] = Field(default_factory=list)


class AudActivity(BaseModel):
    kind: Literal["activity"]
    status: Literal["active", "suspended", "churned"]


class AudSignupRange(BaseModel):
    kind: Literal["signup_range"]
    from_: str = Field(..., alias="from")
    to: str


Audience = Union[AudAll, AudUsers, AudPlan, AudActivity, AudSignupRange]


async def _recipient_user_ids(conn, audience: dict) -> list[UUID]:
    kind = audience.get("kind")
    if kind == "all":
        rows = await conn.fetch("SELECT id FROM users WHERE admin_role IS NULL")
        return [r["id"] for r in rows]
    if kind == "users":
        return [UUID(x) for x in audience.get("user_ids", [])]
    if kind == "plan":
        plans = audience.get("plans") or []
        if not plans:
            return []
        rows = await conn.fetch(
            """SELECT u.id FROM users u
               LEFT JOIN subscriptions s ON s.user_id = u.id
               WHERE u.admin_role IS NULL AND coalesce(s.plan_id,'free') = ANY($1::text[])""",
            plans,
        )
        return [r["id"] for r in rows]
    if kind == "activity":
        rows = await conn.fetch(
            "SELECT id FROM users WHERE admin_role IS NULL AND coalesce(status,'active') = $1",
            audience.get("status"),
        )
        return [r["id"] for r in rows]
    if kind == "signup_range":
        rows = await conn.fetch(
            """SELECT id FROM users
                WHERE admin_role IS NULL
                  AND created_at >= $1::timestamptz
                  AND created_at <= $2::timestamptz""",
            audience.get("from"), audience.get("to"),
        )
        return [r["id"] for r in rows]
    return []


async def _fanout(conn, recipients: list[UUID], title: str, message: str, type_: str) -> None:
    """Insert per-user rows into the existing ``notifications`` table so the
    user-facing bell picks up the broadcast.

    Severity mapping: critical→error, warning→warning, info→info.
    """
    sev = {"critical": "error", "warning": "warning", "info": "info"}.get(type_, "info")
    # Batched insert — VALUES list is fine for typical broadcast sizes.
    for uid in recipients:
        try:
            await conn.execute(
                """INSERT INTO notifications
                       (user_id, category, severity, title, description)
                   VALUES ($1, 'system', $2, $3, $4)""",
                uid, sev, title, message,
            )
        except Exception:
            logger.warning("broadcast fanout: insert failed for user=%s", uid, exc_info=True)


# ── endpoints ─────────────────────────────────────────────────────────────────


class BroadcastIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    message: str = Field(..., min_length=1, max_length=8000)
    type: Literal["info", "warning", "critical"] = "info"
    audience: dict  # one of AudAll / AudUsers / AudPlan / AudActivity / AudSignupRange
    scheduled_for: Optional[str] = None  # ISO-8601 timestamp


def _shape_broadcast(r) -> dict:
    aud = r["audience"]
    if isinstance(aud, str):
        try:
            aud = json.loads(aud)
        except Exception:
            aud = {"kind": "all"}
    return {
        "id": str(r["id"]),
        "title": r["title"],
        "message": r["message"],
        "type": r["type"],
        "audience": aud,
        "scheduled_for": _iso(r["scheduled_for"]),
        "sent_at": _iso(r["sent_at"]),
        "delivery_status": r["delivery_status"],
        "recipient_count": int(r["recipient_count"] or 0),
        "created_by": r["created_by_name"],
    }


@router.get("")
async def list_broadcasts(
    _caller: AdminCaller = Depends(require_roles("support_admin", "analytics_admin")),
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, title, message, type, audience, scheduled_for, sent_at,
                      delivery_status, recipient_count, created_by_name
                 FROM admin_broadcasts
                ORDER BY COALESCE(sent_at, scheduled_for, created_at) DESC
                LIMIT 200"""
        )
    return {"notifications": [_shape_broadcast(r) for r in rows]}


@router.post("")
async def send_broadcast(
    body: BroadcastIn,
    caller: AdminCaller = Depends(require_roles("support_admin")),
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        recipients = await _recipient_user_ids(conn, body.audience)
        scheduled = bool(body.scheduled_for)
        if scheduled:
            row = await conn.fetchrow(
                """INSERT INTO admin_broadcasts
                      (title, message, type, audience, scheduled_for,
                       delivery_status, recipient_count, created_by, created_by_name)
                   VALUES ($1, $2, $3, $4::jsonb, $5::timestamptz,
                           'scheduled', $6, $7, $8)
                RETURNING id""",
                body.title, body.message, body.type, json.dumps(body.audience),
                body.scheduled_for, len(recipients), caller.id, caller.name,
            )
            await audit_log(
                caller, action="Scheduled broadcast",
                target_type="notification", target_id=str(row["id"]),
                target_label=body.title,
                detail=f"{len(recipients)} recipients · for {body.scheduled_for}",
            )
            return {"ok": True, "id": str(row["id"]), "delivery_status": "scheduled",
                    "recipient_count": len(recipients)}

        # Send now: fan out to user bell, then record as sent
        await _fanout(conn, recipients, body.title, body.message, body.type)
        row = await conn.fetchrow(
            """INSERT INTO admin_broadcasts
                  (title, message, type, audience, sent_at,
                   delivery_status, recipient_count, created_by, created_by_name)
               VALUES ($1, $2, $3, $4::jsonb, now(),
                       'sent', $5, $6, $7)
            RETURNING id""",
            body.title, body.message, body.type, json.dumps(body.audience),
            len(recipients), caller.id, caller.name,
        )
        await audit_log(
            caller, action="Sent broadcast",
            target_type="notification", target_id=str(row["id"]),
            target_label=body.title,
            detail=f"{len(recipients)} recipients",
        )
        return {"ok": True, "id": str(row["id"]), "delivery_status": "sent",
                "recipient_count": len(recipients)}


@router.post("/{broadcast_id}/cancel")
async def cancel_broadcast(
    broadcast_id: UUID,
    caller: AdminCaller = Depends(require_roles("support_admin")),
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """UPDATE admin_broadcasts
                  SET delivery_status = 'cancelled'
                WHERE id = $1 AND delivery_status = 'scheduled'
            RETURNING title""",
            broadcast_id,
        )
    if not row:
        raise HTTPException(404, "Not found or not cancellable")
    await audit_log(
        caller, action="Cancelled scheduled broadcast",
        target_type="notification", target_id=str(broadcast_id), target_label=row["title"],
    )
    return {"ok": True}
