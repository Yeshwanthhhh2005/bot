"""Support complaints / ticketing.

User endpoints (authenticated):

  POST   /api/complaints        Create a ticket. Returns the ticket with its
                                generated ``ticket_id`` (e.g. ``TKT-00123``).
  GET    /api/complaints/my     List the current user's tickets, newest first.
  GET    /api/complaints/{id}   Detail view (ownership-checked). Includes
                                status_history timeline + attachment.

Admin endpoints (require ``users.is_admin = TRUE``):

  GET    /api/complaints              List all tickets (paginated).
  PATCH  /api/complaints/{id}/status  Update status + push a history entry.
  PATCH  /api/complaints/{id}/respond Set admin_response + push history entry.

Both admin PATCH endpoints fire a dashboard notification to the ticket
owner via ``server.notifications.create_notification`` so users see the
update on their bell.

Notes:
  * ``ticket_id`` uses a Postgres sequence + LPAD for monotonic, human-
    quotable IDs like ``TKT-00001``.
  * ``attachment`` accepts an optional base64 data URL (image/* only, 2 MB
    cap). Same shape as the reviews endpoint — kept inline because a
    separate file-upload route + storage backend was out of scope.
  * ``status_history`` is a JSONB array; every transition is appended atomically
    via ``jsonb_insert`` so the audit trail is correct even under concurrent
    admin edits.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from server.auth import TokenData, get_current_user
from server.database import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/complaints", tags=["complaints"])

# Attachment cap mirrors reviews.py: 2 MB base64 (≈ 1.5 MB raw image).
_MAX_ATTACHMENT_BYTES = 2 * 1024 * 1024
_ALLOWED_ATTACHMENT_PREFIXES = (
    "data:image/png;base64,",
    "data:image/jpeg;base64,",
    "data:image/jpg;base64,",
    "data:image/gif;base64,",
    "data:image/webp;base64,",
)

ComplaintType = Literal[
    "technical", "billing", "access", "feature_broken",
    "privacy", "downtime", "other",
]
ComplaintPriority = Literal["low", "medium", "high"]
ComplaintStatus = Literal["open", "in_progress", "resolved", "closed"]


# ── Models ──────────────────────────────────────────────────────────────────

class ComplaintIn(BaseModel):
    complaint_type: ComplaintType = "other"
    subject: str = Field(..., min_length=3, max_length=200)
    description: str = Field(..., min_length=10, max_length=8000)
    priority: ComplaintPriority = "medium"
    attachment: Optional[str] = Field(default=None, max_length=_MAX_ATTACHMENT_BYTES)

    @field_validator("subject", "description")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("cannot be empty")
        return v

    @field_validator("attachment")
    @classmethod
    def _validate_attachment(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        if not v.startswith(_ALLOWED_ATTACHMENT_PREFIXES):
            raise ValueError("attachment must be a data: URL of an image")
        if len(v) > _MAX_ATTACHMENT_BYTES:
            raise ValueError(
                f"attachment too large; max {_MAX_ATTACHMENT_BYTES // 1024 // 1024} MB"
            )
        return v


class StatusUpdateIn(BaseModel):
    status: ComplaintStatus
    note: Optional[str] = Field(default=None, max_length=500)


class RespondIn(BaseModel):
    admin_response: str = Field(..., min_length=1, max_length=4000)


class ComplaintOut(BaseModel):
    id: UUID
    ticket_id: str
    complaint_type: ComplaintType
    subject: str
    description: str
    priority: ComplaintPriority
    status: ComplaintStatus
    admin_response: Optional[str]
    has_attachment: bool
    status_history: list[dict]
    created_at: str
    updated_at: str


# ── Helpers ─────────────────────────────────────────────────────────────────

def _iso(v) -> str:
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v)


def _row_to_out(row) -> ComplaintOut:
    history = row["status_history"]
    if isinstance(history, str):
        history = json.loads(history)
    return ComplaintOut(
        id=row["id"],
        ticket_id=row["ticket_id"],
        complaint_type=row["complaint_type"],
        subject=row["subject"],
        description=row["description"],
        priority=row["priority"],
        status=row["status"],
        admin_response=row["admin_response"],
        has_attachment=bool(row["attachment"]),
        status_history=list(history or []),
        created_at=_iso(row["created_at"]),
        updated_at=_iso(row["updated_at"]),
    )


async def _require_admin(pool, user_id) -> None:
    """Raise 403 unless the calling user has users.is_admin = TRUE."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT is_admin FROM users WHERE id = $1", user_id,
        )
    if not row or not row["is_admin"]:
        raise HTTPException(403, detail="Admin access required")


async def _next_ticket_id(conn) -> str:
    """Pull the next value from the sequence and format as TKT-NNNNN."""
    n = await conn.fetchval("SELECT nextval('complaints_ticket_seq')")
    return f"TKT-{int(n):05d}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── User endpoints ──────────────────────────────────────────────────────────

@router.post("", response_model=ComplaintOut, status_code=201)
async def create_complaint(
    body: ComplaintIn,
    current_user: TokenData = Depends(get_current_user),
) -> ComplaintOut:
    """Create a new ticket and seed its status history with the initial 'open'."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    initial_history = [{
        "status": "open",
        "at": _now_iso(),
        "note": "Ticket created",
    }]

    async with pool.acquire() as conn:
        ticket_id = await _next_ticket_id(conn)
        row = await conn.fetchrow(
            """INSERT INTO complaints
                   (ticket_id, user_id, complaint_type, subject, description,
                    priority, attachment, status, status_history)
               VALUES ($1, $2, $3, $4, $5, $6, $7, 'open', $8::jsonb)
               RETURNING id, ticket_id, complaint_type, subject, description,
                         priority, status, admin_response, attachment,
                         status_history, created_at, updated_at""",
            ticket_id,
            current_user.user_id,
            body.complaint_type,
            body.subject,
            body.description,
            body.priority,
            body.attachment,
            json.dumps(initial_history),
        )

    logger.info(
        "complaint created ticket=%s user=%s type=%s priority=%s",
        ticket_id, current_user.user_id, body.complaint_type, body.priority,
    )
    return _row_to_out(row)


@router.get("/my")
async def list_my_complaints(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Return the current user's complaints, newest first."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, ticket_id, complaint_type, subject, description,
                      priority, status, admin_response, attachment,
                      status_history, created_at, updated_at
               FROM   complaints
               WHERE  user_id = $1
               ORDER  BY created_at DESC
               LIMIT  $2 OFFSET $3""",
            current_user.user_id, limit, offset,
        )
        total = await conn.fetchval(
            "SELECT count(*) FROM complaints WHERE user_id = $1",
            current_user.user_id,
        )

    return {
        "complaints": [_row_to_out(r) for r in rows],
        "total": int(total or 0),
    }


@router.get("/{complaint_id}", response_model=ComplaintOut)
async def get_complaint(
    complaint_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> ComplaintOut:
    """Detail view. Owner gets their own; admins get any."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT c.id, c.ticket_id, c.complaint_type, c.subject,
                      c.description, c.priority, c.status, c.admin_response,
                      c.attachment, c.status_history, c.created_at, c.updated_at,
                      c.user_id, u_caller.is_admin
               FROM   complaints c
               CROSS  JOIN LATERAL (
                   SELECT is_admin FROM users WHERE id = $2
               ) u_caller
               WHERE  c.id = $1""",
            complaint_id, current_user.user_id,
        )
    if not row:
        raise HTTPException(404, detail="Complaint not found")
    if row["user_id"] != current_user.user_id and not row["is_admin"]:
        # Same response as 404 to avoid revealing ticket existence.
        raise HTTPException(404, detail="Complaint not found")
    return _row_to_out(row)


@router.get("/{complaint_id}/attachment")
async def get_complaint_attachment(
    complaint_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Return the attachment data URL (owner or admin only)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT c.attachment, c.user_id,
                      (SELECT is_admin FROM users WHERE id = $2) AS is_admin
               FROM   complaints c WHERE c.id = $1""",
            complaint_id, current_user.user_id,
        )
    if not row:
        raise HTTPException(404, detail="Complaint not found")
    if row["user_id"] != current_user.user_id and not row["is_admin"]:
        raise HTTPException(404, detail="Complaint not found")
    if not row["attachment"]:
        raise HTTPException(404, detail="No attachment")
    return {"attachment": row["attachment"]}


# ── Admin endpoints ─────────────────────────────────────────────────────────

@router.get("")
async def list_all_complaints(
    status: Optional[ComplaintStatus] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Admin: list every ticket. Filter by status optional."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_admin(pool, current_user.user_id)

    conditions = []
    params: list = []
    if status is not None:
        params.append(status)
        conditions.append(f"status = ${len(params)}")
    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    params += [limit, offset]

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""SELECT id, ticket_id, complaint_type, subject, description,
                       priority, status, admin_response, attachment,
                       status_history, created_at, updated_at
                FROM   complaints
                {where}
                ORDER  BY created_at DESC
                LIMIT  ${len(params) - 1} OFFSET ${len(params)}""",
            *params,
        )
    return {"complaints": [_row_to_out(r) for r in rows]}


async def _notify_ticket_owner(
    pool,
    complaint_id: UUID,
    *,
    title: str,
    description: str,
    severity: str = "info",
) -> None:
    """Fire a dashboard notification to the user who owns this ticket.

    Swallows errors — the admin's status update must not fail because
    notifications can't be written.
    """
    try:
        from server.notifications import create_notification
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT user_id, ticket_id FROM complaints WHERE id = $1",
                complaint_id,
            )
        if not row:
            return
        await create_notification(
            pool,
            user_id=row["user_id"],
            category="system",
            severity=severity,
            title=title,
            description=description,
            link="/app/help",
            metadata={"ticket_id": row["ticket_id"], "complaint_id": str(complaint_id)},
        )
    except Exception:
        logger.exception("complaints: notify owner failed for %s", complaint_id)


@router.patch("/{complaint_id}/status", response_model=ComplaintOut)
async def admin_update_status(
    complaint_id: UUID,
    body: StatusUpdateIn,
    current_user: TokenData = Depends(get_current_user),
) -> ComplaintOut:
    """Admin: update a ticket's status and append a history entry."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_admin(pool, current_user.user_id)

    entry = {
        "status": body.status,
        "at": _now_iso(),
        "note": (body.note or None),
    }

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """UPDATE complaints
               SET status = $2,
                   status_history = status_history || $3::jsonb,
                   updated_at = now()
               WHERE id = $1
               RETURNING id, ticket_id, complaint_type, subject, description,
                         priority, status, admin_response, attachment,
                         status_history, created_at, updated_at""",
            complaint_id, body.status, json.dumps([entry]),
        )
    if not row:
        raise HTTPException(404, detail="Complaint not found")

    # Notify the user of the status change.
    pretty = body.status.replace("_", " ").title()
    await _notify_ticket_owner(
        pool,
        complaint_id,
        title=f"Ticket {row['ticket_id']} is now {pretty}",
        description=body.note or f"Status updated to {pretty}.",
        severity=(
            "success" if body.status == "resolved"
            else "warning" if body.status == "closed"
            else "info"
        ),
    )
    return _row_to_out(row)


@router.patch("/{complaint_id}/respond", response_model=ComplaintOut)
async def admin_respond(
    complaint_id: UUID,
    body: RespondIn,
    current_user: TokenData = Depends(get_current_user),
) -> ComplaintOut:
    """Admin: set/replace the admin response text on a ticket."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_admin(pool, current_user.user_id)

    entry = {
        "status": "response_added",
        "at": _now_iso(),
        "note": body.admin_response[:200],
    }

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """UPDATE complaints
               SET admin_response = $2,
                   status_history = status_history || $3::jsonb,
                   updated_at = now()
               WHERE id = $1
               RETURNING id, ticket_id, complaint_type, subject, description,
                         priority, status, admin_response, attachment,
                         status_history, created_at, updated_at""",
            complaint_id, body.admin_response, json.dumps([entry]),
        )
    if not row:
        raise HTTPException(404, detail="Complaint not found")

    await _notify_ticket_owner(
        pool,
        complaint_id,
        title=f"Ticket {row['ticket_id']} has a reply",
        description="Our team has responded to your complaint. Open it to read the reply.",
        severity="info",
    )
    return _row_to_out(row)
