"""
Customers API — authenticated customer profiles with persistent memory.

GET    /api/projects/{project_id}/customers
GET    /api/projects/{project_id}/customers/{customer_id}
DELETE /api/projects/{project_id}/customers/{customer_id}/memory/{key}
GET    /api/projects/{project_id}/identity-secret
POST   /api/projects/{project_id}/identity-secret/rotate
"""
from __future__ import annotations

import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import Response

from server.auth import TokenData, get_current_user
from server.database import get_pool
from server.routes.projects import check_project_permission

router = APIRouter(prefix="/api/projects/{project_id}", tags=["customers"])


# ── Helpers ────────────────────────────────────────────────────────────────────

def _row_to_customer_summary(r) -> dict:
    return {
        "id": str(r["id"]),
        "external_id": r["external_id"],
        "email": r["email"],
        "name": r["name"],
        "phone": r["phone"],
        "metadata": dict(r["metadata"] or {}),
        "created_at": r["created_at"].isoformat(),
        "last_seen_at": r["last_seen_at"].isoformat(),
        "memory_count": int(r["memory_count"]),
        "session_count": int(r["session_count"]),
    }


# ── List customers ─────────────────────────────────────────────────────────────

@router.get("/customers")
async def list_customers(
    project_id: UUID,
    search: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=25, ge=1, le=100),
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "read")

    offset = (page - 1) * limit
    params: list = [project_id]
    where = "WHERE c.project_id = $1"

    if search.strip():
        params.append(f"%{search.strip()}%")
        n = len(params)
        where += (
            f" AND (c.email ILIKE ${n} OR c.name ILIKE ${n} OR c.external_id ILIKE ${n})"
        )

    async with pool.acquire() as conn:
        total: int = await conn.fetchval(
            f"SELECT COUNT(*) FROM customers c {where}", *params
        )
        rows = await conn.fetch(
            f"""SELECT c.id, c.external_id, c.email, c.name, c.phone, c.metadata,
                       c.created_at, c.last_seen_at,
                       (SELECT COUNT(*) FROM customer_memory cm WHERE cm.customer_id = c.id) AS memory_count,
                       (SELECT COUNT(*) FROM chat_sessions cs WHERE cs.customer_id = c.id) AS session_count
                FROM customers c {where}
                ORDER BY c.last_seen_at DESC
                LIMIT ${len(params)+1} OFFSET ${len(params)+2}""",
            *params, limit, offset,
        )

    return {
        "items": [_row_to_customer_summary(r) for r in rows],
        "total": total,
        "page": page,
        "limit": limit,
    }


# ── Customer detail ────────────────────────────────────────────────────────────

@router.get("/customers/{customer_id}")
async def get_customer(
    project_id: UUID,
    customer_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "read")

    async with pool.acquire() as conn:
        customer = await conn.fetchrow(
            "SELECT * FROM customers WHERE id = $1 AND project_id = $2",
            customer_id, project_id,
        )
        if not customer:
            raise HTTPException(404, detail="Customer not found")

        memory = await conn.fetch(
            "SELECT id, key, value, source, created_at FROM customer_memory "
            "WHERE customer_id = $1 ORDER BY created_at DESC",
            customer_id,
        )

        sessions = await conn.fetch(
            """SELECT s.id, s.created_at, s.updated_at,
                      (SELECT COUNT(*) FROM messages WHERE session_id = s.id) AS msg_count
               FROM chat_sessions s
               WHERE s.customer_id = $1
               ORDER BY s.created_at DESC LIMIT 20""",
            customer_id,
        )

    return {
        "id": str(customer["id"]),
        "external_id": customer["external_id"],
        "email": customer["email"],
        "name": customer["name"],
        "phone": customer["phone"],
        "metadata": dict(customer["metadata"] or {}),
        "created_at": customer["created_at"].isoformat(),
        "last_seen_at": customer["last_seen_at"].isoformat(),
        "memory": [
            {
                "id": str(m["id"]),
                "key": m["key"],
                "value": m["value"],
                "source": m["source"],
                "created_at": m["created_at"].isoformat(),
            }
            for m in memory
        ],
        "sessions": [
            {
                "id": str(s["id"]),
                "created_at": s["created_at"].isoformat(),
                "updated_at": s["updated_at"].isoformat() if s["updated_at"] else None,
                "msg_count": int(s["msg_count"]),
            }
            for s in sessions
        ],
    }


# ── Delete memory entry ────────────────────────────────────────────────────────

@router.delete(
    "/customers/{customer_id}/memory/{key}",
    status_code=204,
    response_class=Response,
)
async def delete_memory_entry(
    project_id: UUID,
    customer_id: UUID,
    key: str = Path(...),
    current_user: TokenData = Depends(get_current_user),
) -> Response:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id FROM customers WHERE id = $1 AND project_id = $2",
            customer_id, project_id,
        )
        if not row:
            raise HTTPException(404, detail="Customer not found")
        await conn.execute(
            "DELETE FROM customer_memory WHERE customer_id = $1 AND key = $2",
            customer_id, key,
        )

    return Response(status_code=204)


# ── Identity secret management ─────────────────────────────────────────────────

@router.get("/identity-secret")
async def get_identity_secret(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT identity_secret FROM projects WHERE id = $1", project_id
        )

    secret = row["identity_secret"] if row else None
    return {"identity_secret": secret}


@router.post("/identity-secret/rotate")
async def rotate_identity_secret(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    new_secret = secrets.token_urlsafe(32)
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE projects SET identity_secret = $1 WHERE id = $2",
            new_secret, project_id,
        )

    return {"identity_secret": new_secret}
