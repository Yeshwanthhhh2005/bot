"""
Team management and audit log routes.

Team endpoints (all require manage_team permission except GET /team which requires view_analytics):
  POST   /api/projects/{project_id}/team/invite          — invite a member
  POST   /api/team/accept-invite/{invite_token}          — accept an invitation
  GET    /api/projects/{project_id}/team                 — list team members
  PUT    /api/projects/{project_id}/team/{member_id}     — change a member's role
  DELETE /api/projects/{project_id}/team/{member_id}     — revoke a member

Audit log endpoint:
  GET    /api/projects/{project_id}/audit-log            — paginated audit entries (admin+ only)
"""
from __future__ import annotations

import asyncio
import logging
import secrets
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from server.audit import log_audit
from server.auth import TokenData, get_current_user
from server.database import get_pool
from server.email import render_team_invite, send_email
from server.permissions import PLAN_TEAM_LIMITS, ROLE_PERMISSIONS, check_project_permission, check_team_member_limit

logger = logging.getLogger(__name__)

router = APIRouter(tags=["teams"])


# ── Pydantic models ───────────────────────────────────────────────────────────

class InviteIn(BaseModel):
    """Request body for inviting a team member."""
    email: str = Field(..., max_length=254, description="Email of the person to invite")
    role: str = Field(..., description="Role to assign: admin, editor, or viewer")


class InviteOut(BaseModel):
    """Confirmation returned after issuing an invite."""
    invite_url: str
    email: str
    role: str
    status: str


class MemberOut(BaseModel):
    """A team member record."""
    id: UUID
    email: str
    role: str
    status: str
    name: Optional[str] = None
    accepted_at: Optional[str] = None
    created_at: Optional[str] = None
    invited_by_email: Optional[str] = None


class RoleUpdateIn(BaseModel):
    """Request body for updating a member's role."""
    role: str = Field(..., description="New role: admin, editor, or viewer")


class AuditEntry(BaseModel):
    """A single audit log entry."""
    id: UUID
    action: str
    resource_type: str
    resource_id: Optional[str] = None
    details: dict = Field(default_factory=dict)
    ip_address: Optional[str] = None
    user_email: Optional[str] = None
    created_at: str


# ── Helpers ───────────────────────────────────────────────────────────────────

def _validate_invite_role(role: str) -> None:
    """Only admin/editor/viewer can be invited; owner cannot be assigned."""
    if role not in ("admin", "editor", "viewer"):
        raise HTTPException(400, detail="Role must be 'admin', 'editor', or 'viewer'")


async def _get_project_owner_id(pool, project_id: UUID) -> UUID:
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT user_id FROM projects WHERE id = $1", project_id)
    if not row:
        raise HTTPException(404, detail="Project not found")
    return row["user_id"]


# ── 1. Invite ─────────────────────────────────────────────────────────────────

@router.post("/api/projects/{project_id}/team/invite", response_model=InviteOut)
async def invite_member(
    project_id: UUID,
    body: InviteIn,
    current_user: TokenData = Depends(get_current_user),
) -> InviteOut:
    """
    Invite someone to collaborate on a project.
    Generates an invite link (email sending is TODO — return the link for now).
    Requires manage_team permission. Owner cannot be invited twice.
    """
    _validate_invite_role(body.role)
    email = body.email.strip().lower()

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")

    await check_project_permission(pool, current_user.user_id, project_id, "manage_team")

    owner_id = await _get_project_owner_id(pool, project_id)
    await check_team_member_limit(pool, owner_id, project_id)

    # Prevent duplicate active/pending invite for the same email
    async with pool.acquire() as conn:
        existing = await conn.fetchrow(
            """SELECT id FROM team_members
               WHERE project_id = $1 AND email = $2 AND status != 'revoked'""",
            project_id, email,
        )
    if existing:
        raise HTTPException(409, detail="This email already has a pending or active invite")

    token = secrets.token_urlsafe(32)

    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO team_members
               (project_id, email, role, status, invited_by, invite_token)
               VALUES ($1, $2, $3, 'pending', $4, $5)""",
            project_id, email, body.role, current_user.user_id, token,
        )

    await log_audit(
        pool,
        user_id=current_user.user_id,
        project_id=project_id,
        action="team.member_invited",
        resource_type="team_member",
        details={"email": email, "role": body.role},
    )

    # Send invite email (fire-and-forget — never blocks the response)
    try:
        async with pool.acquire() as conn:
            proj_row = await conn.fetchrow(
                "SELECT name FROM projects WHERE id = $1", project_id
            )
        project_name = (proj_row["name"] if proj_row else None) or "a project"
        from server.config import get_settings
        base_url = (get_settings().base_url or "").rstrip("/")
        invite_url = f"{base_url}/invite/{token}"
        subject, html = render_team_invite(
            current_user.email, project_name, body.role, invite_url
        )
        asyncio.create_task(send_email(email, subject, html))
    except Exception:
        logger.warning("invite_member: failed to schedule invite email", exc_info=True)

    return InviteOut(
        invite_url=f"/invite/{token}",
        email=email,
        role=body.role,
        status="pending",
    )


# ── 2. Accept invite ──────────────────────────────────────────────────────────

class AcceptInviteOut(BaseModel):
    """Result of accepting a team invitation."""
    project_id: UUID
    project_name: str
    role: str


@router.post("/api/team/accept-invite/{invite_token}", response_model=AcceptInviteOut)
async def accept_invite(
    invite_token: str,
    current_user: TokenData = Depends(get_current_user),
) -> AcceptInviteOut:
    """
    Accept a pending team invitation.
    The logged-in user's email must match the invite email.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT tm.id, tm.project_id, tm.email, tm.role, tm.status,
                      p.name AS project_name
               FROM team_members tm
               JOIN projects p ON p.id = tm.project_id
               WHERE tm.invite_token = $1""",
            invite_token,
        )
    if not row:
        raise HTTPException(404, detail="Invite not found or already used")
    if row["status"] != "pending":
        raise HTTPException(409, detail="This invite has already been accepted or revoked")
    if row["email"].lower() != current_user.email.lower():
        raise HTTPException(403, detail="This invite was sent to a different email address")

    async with pool.acquire() as conn:
        await conn.execute(
            """UPDATE team_members
               SET user_id = $1, status = 'active', accepted_at = NOW(), invite_token = NULL
               WHERE id = $2""",
            current_user.user_id, row["id"],
        )

    await log_audit(
        pool,
        user_id=current_user.user_id,
        project_id=row["project_id"],
        action="team.invite_accepted",
        resource_type="team_member",
        resource_id=str(row["id"]),
        details={"role": row["role"]},
    )

    return AcceptInviteOut(
        project_id=row["project_id"],
        project_name=row["project_name"],
        role=row["role"],
    )


# ── 3. List members ───────────────────────────────────────────────────────────

@router.get("/api/projects/{project_id}/team", response_model=list[MemberOut])
async def list_team(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> list[MemberOut]:
    """
    List all team members for a project (active, pending, and revoked).
    Accessible to any project member (viewer+).
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")

    await check_project_permission(pool, current_user.user_id, project_id, "view_analytics")

    async with pool.acquire() as conn:
        # Include the owner as the first entry
        proj_row = await conn.fetchrow(
            "SELECT user_id FROM projects WHERE id = $1", project_id
        )
        owner_id = proj_row["user_id"] if proj_row else None

        owner_user = None
        if owner_id:
            owner_user = await conn.fetchrow(
                "SELECT email FROM users WHERE id = $1", owner_id
            )

        rows = await conn.fetch(
            """SELECT tm.id, tm.email, tm.role, tm.status,
                      tm.accepted_at, tm.created_at,
                      u.email AS user_email,
                      inv.email AS inviter_email
               FROM team_members tm
               LEFT JOIN users u   ON u.id   = tm.user_id
               LEFT JOIN users inv ON inv.id = tm.invited_by
               WHERE tm.project_id = $1
               ORDER BY tm.created_at ASC""",
            project_id,
        )

    members: list[MemberOut] = []

    # Prepend owner as a synthetic entry
    if owner_user:
        members.append(MemberOut(
            id=owner_id,  # type: ignore[arg-type]
            email=owner_user["email"],
            role="owner",
            status="active",
            name=None,
            accepted_at=None,
            created_at=None,
            invited_by_email=None,
        ))

    for r in rows:
        members.append(MemberOut(
            id=r["id"],
            email=r["email"],
            role=r["role"],
            status=r["status"],
            name=None,
            accepted_at=r["accepted_at"].isoformat() if r["accepted_at"] else None,
            created_at=r["created_at"].isoformat() if r["created_at"] else None,
            invited_by_email=r["inviter_email"],
        ))

    return members


# ── 4. Update role ────────────────────────────────────────────────────────────

@router.put("/api/projects/{project_id}/team/{member_id}", response_model=MemberOut)
async def update_member_role(
    project_id: UUID,
    member_id: UUID,
    body: RoleUpdateIn,
    current_user: TokenData = Depends(get_current_user),
) -> MemberOut:
    """
    Change a team member's role. Cannot change the owner's role or your own.
    Requires manage_team permission.
    """
    _validate_invite_role(body.role)

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")

    await check_project_permission(pool, current_user.user_id, project_id, "manage_team")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT user_id, email, role FROM team_members WHERE id = $1 AND project_id = $2",
            member_id, project_id,
        )
    if not row:
        raise HTTPException(404, detail="Team member not found")
    if row["user_id"] == current_user.user_id:
        raise HTTPException(400, detail="You cannot change your own role")

    old_role = row["role"]
    async with pool.acquire() as conn:
        updated = await conn.fetchrow(
            """UPDATE team_members SET role = $1
               WHERE id = $2 AND project_id = $3
               RETURNING id, email, role, status, accepted_at, created_at""",
            body.role, member_id, project_id,
        )

    await log_audit(
        pool,
        user_id=current_user.user_id,
        project_id=project_id,
        action="team.role_changed",
        resource_type="team_member",
        resource_id=str(member_id),
        details={"email": row["email"], "old_role": old_role, "new_role": body.role},
    )

    return MemberOut(
        id=updated["id"],
        email=updated["email"],
        role=updated["role"],
        status=updated["status"],
        accepted_at=updated["accepted_at"].isoformat() if updated["accepted_at"] else None,
        created_at=updated["created_at"].isoformat() if updated["created_at"] else None,
    )


# ── 5. Remove / revoke ────────────────────────────────────────────────────────

@router.delete("/api/projects/{project_id}/team/{member_id}", status_code=200)
async def remove_member(
    project_id: UUID,
    member_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """
    Revoke a team member's access (soft delete — kept for audit trail).
    Cannot remove the project owner. Requires manage_team permission.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")

    await check_project_permission(pool, current_user.user_id, project_id, "manage_team")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT user_id, email FROM team_members WHERE id = $1 AND project_id = $2",
            member_id, project_id,
        )
    if not row:
        raise HTTPException(404, detail="Team member not found")

    # Prevent revoking the project owner (they're not actually in this table, but guard anyway)
    owner_id = await _get_project_owner_id(pool, project_id)
    if row["user_id"] == owner_id:
        raise HTTPException(400, detail="Cannot remove the project owner")

    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE team_members SET status = 'revoked' WHERE id = $1", member_id
        )

    await log_audit(
        pool,
        user_id=current_user.user_id,
        project_id=project_id,
        action="team.member_removed",
        resource_type="team_member",
        resource_id=str(member_id),
        details={"email": row["email"]},
    )

    return {"removed": True}


# ── 6. Audit log ──────────────────────────────────────────────────────────────

class AuditLogOut(BaseModel):
    """Paginated audit log response."""
    items: list[AuditEntry]
    total: int
    page: int
    limit: int


@router.get("/api/projects/{project_id}/audit-log", response_model=AuditLogOut)
async def get_audit_log(
    project_id: UUID,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    action: str = Query(default=""),
    resource_type: str = Query(default=""),
    current_user: TokenData = Depends(get_current_user),
) -> AuditLogOut:
    """
    Return paginated audit log for a project.
    Requires manage_team permission (admin+ plans only — gated in UI).
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")

    await check_project_permission(pool, current_user.user_id, project_id, "manage_team")

    offset = (page - 1) * limit
    filters: list[str] = ["al.project_id = $1"]
    params: list = [project_id]
    idx = 2

    if action:
        filters.append(f"al.action = ${idx}")
        params.append(action)
        idx += 1
    if resource_type:
        filters.append(f"al.resource_type = ${idx}")
        params.append(resource_type)
        idx += 1

    where = " AND ".join(filters)

    async with pool.acquire() as conn:
        count_row = await conn.fetchrow(
            f"SELECT count(*) AS n FROM audit_log al WHERE {where}",
            *params,
        )
        total = int(count_row["n"]) if count_row else 0

        rows = await conn.fetch(
            f"""SELECT al.id, al.action, al.resource_type, al.resource_id,
                       al.details, al.ip_address, al.created_at,
                       u.email AS user_email
                FROM audit_log al
                LEFT JOIN users u ON u.id = al.user_id
                WHERE {where}
                ORDER BY al.created_at DESC
                LIMIT ${idx} OFFSET ${idx + 1}""",
            *params, limit, offset,
        )

    items = [
        AuditEntry(
            id=r["id"],
            action=r["action"],
            resource_type=r["resource_type"],
            resource_id=r["resource_id"],
            details=dict(r["details"]) if r["details"] else {},
            ip_address=r["ip_address"],
            user_email=r["user_email"],
            created_at=r["created_at"].isoformat(),
        )
        for r in rows
    ]

    return AuditLogOut(items=items, total=total, page=page, limit=limit)
