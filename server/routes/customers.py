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
from server.tenant_db import acquire_for_project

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

    # Tenant-scoped: RLS on customers / customer_memory / chat_sessions
    # enforces project_id isolation even if the WHERE clause has a bug.
    async with acquire_for_project(project_id) as conn:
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

    async with acquire_for_project(project_id) as conn:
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


# ── GDPR Article 20 — data export ──────────────────────────────────────────────

@router.get("/customers/{customer_id}/export")
async def export_customer_data(
    project_id: UUID,
    customer_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """
    Return every datum we hold about a customer: profile, persistent memory,
    chat sessions, all messages. Satisfies GDPR Article 20 (data portability).
    The response is plain JSON and safe to deliver directly to the data
    subject.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    async with acquire_for_project(project_id) as conn:
        profile = await conn.fetchrow(
            """SELECT id, external_id, email, name, phone, metadata,
                      created_at, last_seen_at
               FROM customers WHERE id = $1 AND project_id = $2""",
            customer_id, project_id,
        )
        if not profile:
            raise HTTPException(404, detail="Customer not found")

        memory = await conn.fetch(
            """SELECT key, value, source, created_at, updated_at
               FROM customer_memory WHERE customer_id = $1
               ORDER BY created_at""",
            customer_id,
        )
        sessions = await conn.fetch(
            """SELECT id, source, created_at FROM chat_sessions
               WHERE customer_id = $1 ORDER BY created_at""",
            customer_id,
        )
        session_ids = [r["id"] for r in sessions]
        messages = []
        if session_ids:
            messages = await conn.fetch(
                """SELECT session_id, role, content, created_at
                   FROM messages WHERE session_id = ANY($1::uuid[])
                   ORDER BY created_at""",
                session_ids,
            )

    return {
        "profile": {
            "id": str(profile["id"]),
            "external_id": profile["external_id"],
            "email": profile["email"],
            "name": profile["name"],
            "phone": profile["phone"],
            "metadata": dict(profile["metadata"] or {}),
            "created_at": profile["created_at"].isoformat(),
            "last_seen_at": profile["last_seen_at"].isoformat(),
        },
        "memory": [
            {
                "key": r["key"],
                "value": r["value"],
                "source": r["source"],
                "created_at": r["created_at"].isoformat(),
                "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None,
            }
            for r in memory
        ],
        "sessions": [
            {
                "id": str(s["id"]),
                "source": s["source"],
                "created_at": s["created_at"].isoformat(),
            }
            for s in sessions
        ],
        "messages": [
            {
                "session_id": str(m["session_id"]),
                "role": m["role"],
                "content": m["content"],
                "created_at": m["created_at"].isoformat(),
            }
            for m in messages
        ],
    }


# ── GDPR Article 17 — right to erasure (cascading delete) ──────────────────────

@router.delete(
    "/customers/{customer_id}",
    status_code=204,
    response_class=Response,
)
async def erase_customer(
    project_id: UUID,
    customer_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> Response:
    """
    Permanently delete every datum we hold about a customer:

      - customer_memory entries
      - chat_messages from every session linked to the customer
      - chat_sessions linked to the customer
      - tool_executions referencing those sessions
      - tool_egress_log entries referencing those sessions
      - the customer row itself

    Audit-logs the deletion (without retaining the PII payload).
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    # IMPORTANT: column names vary per table — verify against schema.sql
    # before adding new cascade targets. The previous version of this
    # endpoint silently swallowed UndefinedColumnError on `session_id` for
    # tables that use `conversation_id` / `turn_id` / `customer_id`, which
    # would have left PII in place while reporting a successful erasure.
    import logging as _erase_log
    _logger = _erase_log.getLogger(__name__)
    erased: dict[str, int] = {}

    def _parse_pg_rowcount(status_string: str) -> int:
        try:
            return int(status_string.split()[-1])
        except Exception:
            return 0

    # RLS-engaged for GDPR erasure: even if a future bug drops the
    # project_id predicate from one of the DELETE statements below, the
    # policy on each tenant table still refuses to touch rows belonging to
    # a different project.
    async with acquire_for_project(project_id) as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                "SELECT id FROM customers WHERE id = $1 AND project_id = $2",
                customer_id, project_id,
            )
            if not row:
                raise HTTPException(404, detail="Customer not found")

            # Collect the ids we need for dependent deletes.
            session_ids = [
                r["id"]
                for r in await conn.fetch(
                    "SELECT id FROM chat_sessions WHERE customer_id = $1",
                    customer_id,
                )
            ]
            turn_ids = [
                r["turn_id"]
                for r in await conn.fetch(
                    "SELECT turn_id FROM agentic_turns WHERE customer_id = $1",
                    customer_id,
                )
            ]

            # tool_egress_log → joined to customer via turn_id (no FK cascade).
            if turn_ids:
                result = await conn.execute(
                    "DELETE FROM tool_egress_log WHERE turn_id = ANY($1::uuid[])",
                    turn_ids,
                )
                erased["tool_egress_log"] = _parse_pg_rowcount(result)

            # tool_executions.conversation_id → chat_sessions.id (ON DELETE
            # SET NULL — would leave PII-bearing rows behind, so delete
            # explicitly).
            if session_ids:
                result = await conn.execute(
                    "DELETE FROM tool_executions WHERE conversation_id = ANY($1::uuid[])",
                    session_ids,
                )
                erased["tool_executions"] = _parse_pg_rowcount(result)

            # agentic_turns links customer_id with ON DELETE SET NULL — we
            # want them GONE for the erased customer.
            result = await conn.execute(
                "DELETE FROM agentic_turns WHERE customer_id = $1", customer_id,
            )
            erased["agentic_turns"] = _parse_pg_rowcount(result)

            # chat_sessions.customer_id → ON DELETE SET NULL on the FK, so
            # we delete explicitly. messages cascade off chat_sessions.
            result = await conn.execute(
                "DELETE FROM chat_sessions WHERE customer_id = $1", customer_id,
            )
            erased["chat_sessions"] = _parse_pg_rowcount(result)

            # customer_memory → cascades when we drop the customer row, but
            # explicit delete here keeps the audit log self-contained.
            result = await conn.execute(
                "DELETE FROM customer_memory WHERE customer_id = $1", customer_id,
            )
            erased["customer_memory"] = _parse_pg_rowcount(result)

            result = await conn.execute(
                "DELETE FROM customers WHERE id = $1 AND project_id = $2",
                customer_id, project_id,
            )
            erased["customers"] = _parse_pg_rowcount(result)

    _logger.info(
        "GDPR erase: customer=%s project=%s rows=%s",
        customer_id, project_id, erased,
    )

    # Fire-and-forget audit (PII intentionally redacted — we log the action,
    # never the contents that were erased).
    try:
        from server.audit import log_audit
        from server.background import spawn
        spawn(
            log_audit(
                pool,
                user_id=current_user.user_id,
                project_id=project_id,
                action="customer.erase",
                resource_type="customer",
                resource_id=str(customer_id),
                details={"rows": erased},
            ),
            name="audit.customer.erase",
        )
    except Exception:
        _logger.exception("GDPR erase: failed to schedule audit log")

    return Response(status_code=204)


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

    async with acquire_for_project(project_id) as conn:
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
