"""Admin: cross-tenant user management."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from server.admin_auth import (
    AdminCaller,
    audit_log,
    get_admin_caller,
    require_roles,
)
from server.database import get_pool
from server.supabase_admin import delete_supabase_auth_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/users", tags=["admin-users"])


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v)


def _row_to_user(r) -> dict:
    """Shape a joined users+subscriptions row into the FE PlatformUser type."""
    return {
        "id": str(r["id"]),
        "business_name": r["business_name"] or r["email"],
        "email": r["email"],
        "contact_name": r["contact_name"] or r["email"],
        "country": r["country"] or "—",
        "registered_at": _iso(r["registered_at"]),
        "last_active_at": _iso(r["last_active_at"]) or _iso(r["registered_at"]),
        "plan": r["plan"] or "free",
        "status": r["status"] or "active",
        "queries_used": int(r["queries_used"] or 0),
        "queries_remaining": int(r["queries_remaining"] or 0),
        "queries_purchased_total": int(r["queries_purchased_total"] or 0),
        "total_spent_usd": round(float(r["total_spent_cents"] or 0) / 100.0, 2),
        "bots_configured": int(r["bots_configured"] or 0),
    }


_USER_SELECT = """
SELECT
  u.id,
  u.email,
  u.created_at                          AS registered_at,
  coalesce(u.status, 'active')          AS status,
  coalesce(p.name, u.email)             AS business_name,
  coalesce(u.email, '')                 AS contact_name,
  ''                                    AS country,
  coalesce(s.plan_id, 'free')           AS plan,
  coalesce(s.total_queries_used, 0)     AS queries_used,
  coalesce(s.remaining_queries, 0)      AS queries_remaining,
  coalesce(s.total_queries_purchased,0) AS queries_purchased_total,
  coalesce((
    SELECT sum(amount_paid) FROM transactions t
    WHERE t.user_id = u.id AND t.status = 'success'
  ), 0)                                 AS total_spent_cents,
  coalesce((SELECT count(*) FROM projects pp WHERE pp.user_id = u.id), 0) AS bots_configured,
  coalesce((
    SELECT max(s2.updated_at) FROM chat_sessions s2
    JOIN projects p2 ON p2.id = s2.project_id
    WHERE p2.user_id = u.id
  ), u.created_at)                      AS last_active_at
FROM users u
LEFT JOIN subscriptions s ON s.user_id = u.id
LEFT JOIN LATERAL (
  SELECT name FROM projects pr WHERE pr.user_id = u.id
  ORDER BY created_at ASC LIMIT 1
) p ON TRUE
"""


@router.get("")
async def list_users(
    _caller: AdminCaller = Depends(require_roles("support_admin", "finance_admin", "analytics_admin")),
    q: Optional[str] = Query(default=None),
    plan: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=250, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> dict:
    where = ["u.admin_role IS NULL"]
    params: list = []
    if q:
        params.append(f"%{q}%")
        where.append(f"(u.email ILIKE ${len(params)} OR EXISTS (SELECT 1 FROM projects p2 WHERE p2.user_id = u.id AND p2.name ILIKE ${len(params)}))")
    if plan:
        params.append(plan)
        where.append(f"coalesce(s.plan_id,'free') = ${len(params)}")
    if status:
        params.append(status)
        where.append(f"coalesce(u.status,'active') = ${len(params)}")

    where_sql = " AND ".join(where)
    params.append(limit)
    params.append(offset)

    sql = f"""{_USER_SELECT} WHERE {where_sql}
              ORDER BY u.created_at DESC
              LIMIT ${len(params) - 1} OFFSET ${len(params)}"""

    count_sql = f"SELECT count(*)::int FROM users u LEFT JOIN subscriptions s ON s.user_id = u.id WHERE {where_sql}"

    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(sql, *params)
        total = await conn.fetchval(count_sql, *params[:-2])

    return {
        "users": [_row_to_user(r) for r in rows],
        "total": int(total or 0),
    }


@router.get("/{user_id}")
async def get_user(
    user_id: UUID,
    _caller: AdminCaller = Depends(require_roles("support_admin", "finance_admin", "analytics_admin")),
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(_USER_SELECT + " WHERE u.id = $1 AND u.admin_role IS NULL", user_id)
    if not row:
        raise HTTPException(404, "User not found")
    return _row_to_user(row)


# ── mutations ─────────────────────────────────────────────────────────────────


class StatusPatch(BaseModel):
    status: Literal["active", "suspended", "churned"]


@router.patch("/{user_id}/status")
async def set_status(
    user_id: UUID,
    body: StatusPatch,
    caller: AdminCaller = Depends(require_roles("support_admin")),
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE users SET status = $1 WHERE id = $2 AND admin_role IS NULL RETURNING email",
            body.status, user_id,
        )
    if not row:
        raise HTTPException(404, "User not found")
    label = row["email"]
    await audit_log(
        caller,
        action=("Suspended user" if body.status == "suspended"
                else "Reactivated user" if body.status == "active"
                else "Marked churned"),
        target_type="user",
        target_id=str(user_id),
        target_label=label,
    )
    return {"ok": True, "status": body.status}


class ResetQueriesIn(BaseModel):
    queries: int = Field(..., ge=0, le=10_000_000)


@router.post("/{user_id}/reset-queries")
async def reset_queries(
    user_id: UUID,
    body: ResetQueriesIn,
    caller: AdminCaller = Depends(require_roles("support_admin", "finance_admin")),
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """UPDATE subscriptions
                  SET remaining_queries = $1,
                      total_queries_used = 0
                WHERE user_id = $2
            RETURNING user_id""",
            body.queries, user_id,
        )
        if not row:
            # No subscription row yet — create one
            await conn.execute(
                """INSERT INTO subscriptions (user_id, plan_id, remaining_queries)
                   VALUES ($1, 'free', $2)
                   ON CONFLICT (user_id) DO UPDATE SET remaining_queries = EXCLUDED.remaining_queries""",
                user_id, body.queries,
            )
        email = await conn.fetchval("SELECT email FROM users WHERE id = $1", user_id)
    await audit_log(
        caller,
        action="Reset query balance",
        target_type="user",
        target_id=str(user_id),
        target_label=email,
        detail=f"New balance: {body.queries}",
    )
    return {"ok": True, "queries_remaining": body.queries}


class OverridePlanIn(BaseModel):
    plan: str = Field(..., min_length=1, max_length=64)


@router.post("/{user_id}/override-plan")
async def override_plan(
    user_id: UUID,
    body: OverridePlanIn,
    caller: AdminCaller = Depends(require_roles("finance_admin", "support_admin")),
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        plan_exists = await conn.fetchval("SELECT 1 FROM plans WHERE id = $1 AND active = TRUE", body.plan)
        if not plan_exists:
            raise HTTPException(400, "Unknown or inactive plan")
        await conn.execute(
            """INSERT INTO subscriptions (user_id, plan_id, last_paid_plan_id)
               VALUES ($1, $2, $2)
               ON CONFLICT (user_id) DO UPDATE
                 SET plan_id = EXCLUDED.plan_id,
                     last_paid_plan_id = EXCLUDED.plan_id""",
            user_id, body.plan,
        )
        email = await conn.fetchval("SELECT email FROM users WHERE id = $1", user_id)
    await audit_log(
        caller,
        action=f"Overrode plan → {body.plan}",
        target_type="user",
        target_id=str(user_id),
        target_label=email,
    )
    return {"ok": True, "plan": body.plan}


@router.delete("/{user_id}", status_code=204)
async def delete_user(
    user_id: UUID,
    caller: AdminCaller = Depends(require_roles("super_admin")),
):
    """Hard-delete a non-admin user from Supabase Auth AND local Postgres.

    Order matters:
      1. Supabase auth row first — if it fails (network, missing key, etc.)
         we refuse the delete so the local row stays consistent. A surviving
         Supabase account would otherwise let the user log back in and
         silently re-create their local row via /api/auth/me.
      2. Pre-clean FK references that don't have ``ON DELETE CASCADE`` —
         ``team_members.invited_by`` and ``audit_log.user_id`` are nullable
         references with no cascade rule, so a raw DELETE on the user would
         hit a FK violation if either table has any rows pointing at them.
      3. Delete the local row — CASCADE handles projects / subscriptions /
         transactions / usage_tracking / api_keys / notifications / reviews /
         complaints / team_members / per-project audit_log entries.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT email, admin_role FROM users WHERE id = $1",
            user_id,
        )
        if not row:
            raise HTTPException(404, "User not found")
        if row["admin_role"]:
            raise HTTPException(409, "Use the admin-removal endpoint to remove admin accounts")

    # ── 1. Supabase first ────────────────────────────────────────────────────
    sb_ok, sb_msg = await delete_supabase_auth_user(user_id)
    if not sb_ok:
        # Don't touch local data — return the Supabase error so the admin
        # can fix the misconfig or retry. 502 because the failure is
        # upstream (Supabase), not invalid input.
        raise HTTPException(502, detail=f"Supabase delete failed — local row not touched. {sb_msg}")

    # ── 2 + 3. Pre-clean + cascade delete in one transaction ────────────────
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                "UPDATE team_members SET invited_by = NULL WHERE invited_by = $1",
                user_id,
            )
            await conn.execute(
                "UPDATE audit_log SET user_id = NULL WHERE user_id = $1",
                user_id,
            )
            await conn.execute("DELETE FROM users WHERE id = $1", user_id)

    await audit_log(
        caller,
        action="Deleted user account (Supabase + Postgres)",
        target_type="user",
        target_id=str(user_id),
        target_label=row["email"],
        detail=f"supabase: {sb_msg}",
    )
