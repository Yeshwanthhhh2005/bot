"""Admin: read-only audit log endpoint."""
from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from server.admin_auth import AdminCaller, require_super_admin
from server.database import get_pool


router = APIRouter(prefix="/api/admin/audit", tags=["admin-audit"])


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v)


@router.get("")
async def list_audit(
    _caller: AdminCaller = Depends(require_super_admin()),
    admin_id: Optional[UUID] = Query(default=None),
    target_type: Optional[str] = Query(default=None),
    from_: Optional[str] = Query(default=None, alias="from"),
    to: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=500, ge=1, le=2000),
) -> dict:
    where = ["1=1"]
    params: list = []
    if admin_id:
        params.append(admin_id)
        where.append(f"admin_id = ${len(params)}")
    if target_type:
        params.append(target_type)
        where.append(f"target_type = ${len(params)}")
    if from_:
        params.append(from_)
        where.append(f"created_at >= ${len(params)}::timestamptz")
    if to:
        params.append(to)
        where.append(f"created_at <= (${len(params)}::date + interval '1 day')")
    if q:
        params.append(f"%{q}%")
        where.append(f"(action ILIKE ${len(params)} OR coalesce(target_label,'') ILIKE ${len(params)} OR coalesce(detail,'') ILIKE ${len(params)})")

    params.append(limit)
    sql = f"""
    SELECT id, admin_id, admin_name, admin_role, action,
           target_type, target_id, target_label, detail, created_at
      FROM admin_audit_log
     WHERE {' AND '.join(where)}
     ORDER BY created_at DESC
     LIMIT ${len(params)}
    """

    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(sql, *params)

    return {
        "entries": [
            {
                "id": str(r["id"]),
                "admin_id": str(r["admin_id"]) if r["admin_id"] else "",
                "admin_name": r["admin_name"],
                "admin_role": r["admin_role"],
                "action": r["action"],
                "target_type": r["target_type"],
                "target_id": r["target_id"] or "",
                "target_label": r["target_label"] or "",
                "detail": r["detail"] or "",
                "created_at": _iso(r["created_at"]),
            }
            for r in rows
        ]
    }
