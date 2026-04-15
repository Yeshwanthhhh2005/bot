"""
Handoff requests API — authenticated dashboard endpoints.
GET  /api/handoff-requests        list pending/resolved handoffs for a project
POST /api/handoff-requests/{id}/resolve   mark resolved
POST /api/handoff-requests/{id}/dismiss   mark dismissed
"""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from server.auth import TokenData, get_current_user
from server.database import get_pool

router = APIRouter(prefix="/api/handoff-requests", tags=["handoffs"])


class HandoffOut(BaseModel):
    id: UUID
    project_id: UUID | None
    session_id: UUID | None
    user_email: str | None
    user_message: str | None
    status: str
    created_at: str


@router.get("", response_model=list[HandoffOut])
async def list_handoffs(
    project_id: UUID | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50),
    offset: int = Query(default=0),
    current_user: TokenData = Depends(get_current_user),
) -> list[HandoffOut]:
    """List handoff requests for the authenticated user's projects."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    if limit < 1 or limit > 200:
        limit = 50
    if offset < 0:
        offset = 0

    # Build WHERE clause — always filter by ownership via projects.user_id
    conditions = ["p.user_id = $1"]
    params: list = [current_user.user_id]

    if project_id is not None:
        params.append(project_id)
        conditions.append(f"h.project_id = ${len(params)}")

    if status and status in ("pending", "resolved", "dismissed"):
        params.append(status)
        conditions.append(f"h.status = ${len(params)}")

    where = " AND ".join(conditions)
    params += [limit, offset]

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT h.id, h.project_id, h.session_id, h.user_email,
                   h.user_message, h.status, h.created_at
            FROM   handoff_requests h
            JOIN   projects p ON p.id = h.project_id
            WHERE  {where}
            ORDER  BY h.created_at DESC
            LIMIT  ${len(params) - 1} OFFSET ${len(params)}
            """,
            *params,
        )

    return [
        HandoffOut(
            id=r["id"],
            project_id=r["project_id"],
            session_id=r["session_id"],
            user_email=r["user_email"],
            user_message=r["user_message"],
            status=r["status"],
            created_at=r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"]),
        )
        for r in rows
    ]


async def _update_status(handoff_id: UUID, new_status: str, user_id: UUID) -> None:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        result = await conn.execute(
            """UPDATE handoff_requests h SET status = $1
               FROM   projects p
               WHERE  h.id = $2 AND h.project_id = p.id AND p.user_id = $3""",
            new_status, handoff_id, user_id,
        )
    if int(result.split()[-1]) == 0:
        raise HTTPException(404, detail="Handoff request not found")


@router.post("/{handoff_id}/resolve", status_code=200)
async def resolve_handoff(
    handoff_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    await _update_status(handoff_id, "resolved", current_user.user_id)
    return {"ok": True}


@router.post("/{handoff_id}/dismiss", status_code=200)
async def dismiss_handoff(
    handoff_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    await _update_status(handoff_id, "dismissed", current_user.user_id)
    return {"ok": True}
