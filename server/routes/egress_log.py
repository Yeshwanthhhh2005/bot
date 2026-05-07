"""
Egress log — read-only view of every outbound HTTP call the tool executor made.

GET /api/projects/{project_id}/egress-log
  ?page=1&limit=50&hostname=<filter>

Access: owner + admin only (manage_config permission).
The table is append-only; there are no mutation endpoints here.
"""
from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from server.auth import TokenData, get_current_user
from server.database import get_pool
from server.permissions import check_project_permission

router = APIRouter(
    prefix="/api/projects/{project_id}/egress-log",
    tags=["Egress Log"],
)

_MAX_LIMIT = 200


# ── Pydantic models ────────────────────────────────────────────────────────────

class EgressEntry(BaseModel):
    id: UUID
    project_id: UUID
    turn_id: Optional[UUID]
    tool_id: Optional[UUID]
    method: str
    url_hostname: str
    url_path: str
    status: str
    bytes_sent: int
    bytes_received: int
    created_at: str


class EgressLogPage(BaseModel):
    items: list[EgressEntry]
    total: int
    page: int
    limit: int


# ── Route ──────────────────────────────────────────────────────────────────────

@router.get("", response_model=EgressLogPage)
async def list_egress_log(
    project_id: UUID,
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=_MAX_LIMIT),
    hostname: Optional[str] = Query(None, description="Exact hostname filter"),
    current_user: TokenData = Depends(get_current_user),
) -> EgressLogPage:
    """Return a paginated, optionally hostname-filtered view of outbound HTTP calls."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    offset = (page - 1) * limit
    h = hostname.strip() if hostname else None

    async with pool.acquire() as conn:
        if h:
            count_row = await conn.fetchrow(
                "SELECT COUNT(*)::int AS n FROM tool_egress_log "
                "WHERE project_id = $1 AND url_hostname = $2",
                project_id, h,
            )
            rows = await conn.fetch(
                """SELECT id, project_id, turn_id, tool_id, method,
                          url_hostname, url_path, status,
                          bytes_sent, bytes_received, created_at
                   FROM tool_egress_log
                   WHERE project_id = $1 AND url_hostname = $2
                   ORDER BY created_at DESC
                   LIMIT $3 OFFSET $4""",
                project_id, h, limit, offset,
            )
        else:
            count_row = await conn.fetchrow(
                "SELECT COUNT(*)::int AS n FROM tool_egress_log WHERE project_id = $1",
                project_id,
            )
            rows = await conn.fetch(
                """SELECT id, project_id, turn_id, tool_id, method,
                          url_hostname, url_path, status,
                          bytes_sent, bytes_received, created_at
                   FROM tool_egress_log
                   WHERE project_id = $1
                   ORDER BY created_at DESC
                   LIMIT $2 OFFSET $3""",
                project_id, limit, offset,
            )

    total = int(count_row["n"]) if count_row else 0
    items = [
        EgressEntry(
            id=r["id"],
            project_id=r["project_id"],
            turn_id=r["turn_id"],
            tool_id=r["tool_id"],
            method=r["method"],
            url_hostname=r["url_hostname"],
            url_path=r["url_path"],
            status=r["status"],
            bytes_sent=r["bytes_sent"],
            bytes_received=r["bytes_received"],
            created_at=r["created_at"].isoformat(),
        )
        for r in rows
    ]
    return EgressLogPage(items=items, total=total, page=page, limit=limit)
