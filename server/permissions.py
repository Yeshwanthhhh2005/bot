"""
Role-based access control for team projects.

Roles and what they can do:
  owner  — everything: billing, delete project, manage team, docs, config, analytics
  admin  — everything except billing and delete project
  editor — upload/delete docs, configure bot/widget, view analytics + conversations
  viewer — view analytics + conversations (read-only)
"""
from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException

# ── Permission → roles that have it ───────────────────────────────────────────
ROLE_PERMISSIONS: dict[str, set[str]] = {
    "owner": {
        "manage_team", "manage_billing", "delete_project",
        "manage_documents", "manage_config",
        "view_analytics", "view_conversations",
        "manage_webhooks", "manage_api_keys", "export",
    },
    "admin": {
        "manage_team",
        "manage_documents", "manage_config",
        "view_analytics", "view_conversations",
        "manage_webhooks", "manage_api_keys", "export",
    },
    "editor": {
        "manage_documents", "manage_config",
        "view_analytics", "view_conversations",
    },
    "viewer": {
        "view_analytics", "view_conversations",
    },
}

# Per-plan team-member limits (owner counts as 1, so effective invited slots = limit - 1)
PLAN_TEAM_LIMITS: dict[str, int] = {
    "free":       1,
    "starter":    3,
    "growth":     10,
    "pro":        25,
    "business":   50,
    "scale":      100,
    "enterprise": 999_999,
}


async def check_project_permission(
    pool,
    user_id: UUID,
    project_id: UUID,
    permission: str,
) -> str:
    """
    Verify user has *permission* on *project_id*.

    Check order:
      1. Is user the project owner (projects.user_id)?  → role = "owner"
      2. Is user an active team member?                 → use their role
      3. Neither                                        → raise 403

    Returns the user's effective role string.
    Raises HTTPException 404 if project not found, 403 if access denied.
    """
    async with pool.acquire() as conn:
        project_row = await conn.fetchrow(
            "SELECT user_id FROM projects WHERE id = $1", project_id
        )
        if not project_row:
            raise HTTPException(404, detail="Project not found")

        if project_row["user_id"] == user_id:
            return "owner"

        member_row = await conn.fetchrow(
            """SELECT role FROM team_members
               WHERE project_id = $1 AND user_id = $2 AND status = 'active'""",
            project_id, user_id,
        )

    if not member_row:
        raise HTTPException(403, detail="You don't have access to this project")

    role: str = member_row["role"]
    if permission not in ROLE_PERMISSIONS.get(role, set()):
        raise HTTPException(
            403,
            detail=f"Your role ({role}) doesn't have '{permission}' permission",
        )
    return role


async def check_team_member_limit(pool, owner_id: UUID, project_id: UUID) -> None:
    """
    Raise 402 if the project owner's plan doesn't allow more team members.
    Free plan → 1 total member (owner only, no invitations).
    """
    from server.usage import get_plan_for_user
    plan = await get_plan_for_user(pool, owner_id)
    plan_id = plan.get("id", "free")
    limit = PLAN_TEAM_LIMITS.get(plan_id, 1)

    if limit <= 1:
        raise HTTPException(
            402,
            detail={
                "detail": "Your Free plan doesn't support team members. Upgrade to Starter or above.",
                "upgrade_url": "/pricing",
                "current_plan": plan_id,
            },
        )

    # Count existing active + pending members (not including the owner)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT count(*) AS n FROM team_members
               WHERE project_id = $1 AND status != 'revoked'""",
            project_id,
        )
    used = int(row["n"]) if row else 0
    # +1 for the owner themselves
    if used + 1 >= limit:
        raise HTTPException(
            402,
            detail={
                "detail": f"Your plan allows {limit} team members. Upgrade to add more.",
                "upgrade_url": "/pricing",
                "current_plan": plan_id,
            },
        )
