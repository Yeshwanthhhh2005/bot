"""Notifications API — list / mark-read / mark-all-read / clear-all.

All endpoints are scoped to the authenticated user via ``user_id``; the row
is also tagged with an optional ``project_id`` so the dashboard can
optionally filter to the active workspace.
"""
from __future__ import annotations

import logging
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from server.auth import TokenData, get_current_user
from server.database import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


class NotificationOut(BaseModel):
    id: UUID
    project_id: Optional[UUID]
    category: str
    severity: str
    title: str
    description: Optional[str]
    link: Optional[str]
    metadata: dict
    read: bool
    read_at: Optional[str]
    created_at: str


class NotificationListOut(BaseModel):
    notifications: list[NotificationOut]
    unread_count: int


def _row_to_out(row) -> NotificationOut:
    created = row["created_at"]
    read_at = row["read_at"]
    return NotificationOut(
        id=row["id"],
        project_id=row["project_id"],
        category=row["category"],
        severity=row["severity"],
        title=row["title"],
        description=row["description"],
        link=row["link"],
        metadata=row["metadata"] if isinstance(row["metadata"], dict) else (
            __import__("json").loads(row["metadata"]) if row["metadata"] else {}
        ),
        read=read_at is not None,
        read_at=read_at.isoformat() if read_at else None,
        created_at=created.isoformat() if hasattr(created, "isoformat") else str(created),
    )


@router.get("", response_model=NotificationListOut)
async def list_notifications(
    project_id: Optional[UUID] = Query(default=None),
    unread_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: TokenData = Depends(get_current_user),
) -> NotificationListOut:
    """List recent notifications for the current user (newest first)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    conditions = ["user_id = $1"]
    params: list = [current_user.user_id]
    if project_id is not None:
        params.append(project_id)
        conditions.append(f"(project_id = ${len(params)} OR project_id IS NULL)")
    if unread_only:
        conditions.append("read_at IS NULL")
    where = " AND ".join(conditions)
    params += [limit, offset]

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""SELECT id, project_id, category, severity, title, description,
                       link, metadata, read_at, created_at
                FROM   notifications
                WHERE  {where}
                ORDER  BY created_at DESC
                LIMIT  ${len(params) - 1} OFFSET ${len(params)}""",
            *params,
        )
        unread_count = await conn.fetchval(
            "SELECT count(*) FROM notifications WHERE user_id = $1 AND read_at IS NULL",
            current_user.user_id,
        )

    return NotificationListOut(
        notifications=[_row_to_out(r) for r in rows],
        unread_count=int(unread_count or 0),
    )


@router.get("/unread-count")
async def unread_count(
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Lightweight endpoint for the bell badge — polled frequently."""
    try:
        pool = await get_pool()
    except RuntimeError:
        return {"unread_count": 0}
    async with pool.acquire() as conn:
        n = await conn.fetchval(
            "SELECT count(*) FROM notifications WHERE user_id = $1 AND read_at IS NULL",
            current_user.user_id,
        )
    return {"unread_count": int(n or 0)}


@router.post("/{notification_id}/read", status_code=200)
async def mark_one_read(
    notification_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        result = await conn.execute(
            """UPDATE notifications SET read_at = now()
               WHERE id = $1 AND user_id = $2 AND read_at IS NULL""",
            notification_id, current_user.user_id,
        )
    if int(result.split()[-1]) == 0:
        # Either not found, not owned, or already read — same response either way.
        return {"ok": True, "updated": 0}
    return {"ok": True, "updated": 1}


@router.post("/read-all", status_code=200)
async def mark_all_read(
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        result = await conn.execute(
            "UPDATE notifications SET read_at = now() WHERE user_id = $1 AND read_at IS NULL",
            current_user.user_id,
        )
    return {"ok": True, "updated": int(result.split()[-1])}


@router.delete("/{notification_id}", status_code=200)
async def delete_notification(
    notification_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM notifications WHERE id = $1 AND user_id = $2",
            notification_id, current_user.user_id,
        )
    if int(result.split()[-1]) == 0:
        raise HTTPException(404, detail="Notification not found")
    return {"ok": True}


@router.delete("", status_code=200)
async def clear_all(
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Clear every notification for the current user."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM notifications WHERE user_id = $1",
            current_user.user_id,
        )
    return {"ok": True, "deleted": int(result.split()[-1])}
