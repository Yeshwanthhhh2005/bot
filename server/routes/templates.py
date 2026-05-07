"""
Templates API — list built-in chatbot templates and apply one to a project.
"""
from __future__ import annotations

import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from server.auth import TokenData, get_current_user
from server.database import get_pool
from server.permissions import check_project_permission
from server.templates import get_all_templates, get_template

router = APIRouter(prefix="/api/templates", tags=["templates"])
projects_router = APIRouter(prefix="/api/projects", tags=["templates"])

# Behavior keys a template writes (and that "Remove" should be able to revert).
# Kept in one place so apply + remove stay aligned.
_TEMPLATE_KEYS = (
    "greeting",
    "fallback_answer",
    "personality",
    "response_length",
    "language",
    "enable_actions",
)

# Validation: catch typos in templates.py before they ship to users as silent
# misconfigurations (e.g. tone="professional" → falls through to the default
# tone block because the widget only accepts the values below).
_VALID_TONES = {"friendly", "formal", "concise", "supportive", "neutral"}
_VALID_LENGTHS = {"short", "medium", "detailed"}


class TemplateOut(BaseModel):
    id: str
    name: str
    description: str
    icon: str
    category: str


class ApplyTemplateOut(BaseModel):
    success: bool
    template_id: str
    template_name: str


class AppliedTemplateOut(BaseModel):
    template_id: str | None
    template_name: str | None


@router.get("", response_model=list[TemplateOut])
async def list_templates(
    _current_user: TokenData = Depends(get_current_user),
) -> list[TemplateOut]:
    """Return all available built-in templates."""
    return [
        TemplateOut(
            id=t["id"],
            name=t["name"],
            description=t["description"],
            icon=t["icon"],
            category=t["category"],
        )
        for t in get_all_templates()
    ]


@router.get("/{template_id}", response_model=TemplateOut)
async def get_template_detail(
    template_id: str,
    _current_user: TokenData = Depends(get_current_user),
) -> TemplateOut:
    """Return a single template by id."""
    t = get_template(template_id)
    if not t:
        raise HTTPException(404, detail="Template not found")
    return TemplateOut(
        id=t["id"],
        name=t["name"],
        description=t["description"],
        icon=t["icon"],
        category=t["category"],
    )


@projects_router.post("/{project_id}/apply-template", response_model=ApplyTemplateOut)
async def apply_template(
    project_id: UUID,
    template_id: str,
    current_user: TokenData = Depends(get_current_user),
) -> ApplyTemplateOut:
    """
    Apply a template's behavior config to a project.
    Only behavior fields are updated — visual/branding config is preserved.

    Permission: any role with `manage_config` (owner / admin / editor).
    Before applying, snapshots the current values of the keys we're about to
    overwrite so "Remove" can actually revert (rather than just delete the
    tracking label).
    """
    t = get_template(template_id)
    if not t:
        raise HTTPException(404, detail="Template not found")

    # Defensive validation — catches future template typos before they reach users.
    beh = t["behavior"]
    if (tone := beh.get("tone")) and tone not in _VALID_TONES:
        raise HTTPException(
            500,
            detail=f"Template '{template_id}' has invalid tone '{tone}'. "
                   f"Allowed: {sorted(_VALID_TONES)}",
        )
    if (length := beh.get("response_length")) and length not in _VALID_LENGTHS:
        raise HTTPException(
            500,
            detail=f"Template '{template_id}' has invalid response_length '{length}'. "
                   f"Allowed: {sorted(_VALID_LENGTHS)}",
        )

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    async with pool.acquire() as conn:
        # Read existing chatbot_config JSONB so we only overwrite relevant fields
        row = await conn.fetchrow(
            "SELECT chatbot_config FROM projects WHERE id = $1", project_id,
        )
        if not row:
            raise HTTPException(404, detail="Project not found")
        raw = row["chatbot_config"]
        cfg: dict = json.loads(raw) if isinstance(raw, str) else (raw or {})

        # Snapshot the keys we're about to overwrite so Remove can restore them.
        # Skip if a snapshot already exists — that's the "before any template was
        # applied" state and we don't want to overwrite it with mid-template state.
        if "_pre_template_snapshot" not in cfg:
            cfg["_pre_template_snapshot"] = {
                k: cfg.get(k, None) for k in _TEMPLATE_KEYS
            }

        # Map template behavior fields → chatbot_config JSONB keys.
        # All fields are guarded the same way for consistent merge semantics.
        if beh.get("welcome_message"):
            cfg["greeting"] = beh["welcome_message"]
        if beh.get("fallback_message"):
            cfg["fallback_answer"] = beh["fallback_message"]
        if beh.get("tone"):
            cfg["personality"] = beh["tone"]
        if beh.get("response_length"):
            cfg["response_length"] = beh["response_length"]
        if beh.get("language"):
            cfg["language"] = beh["language"]
        if "enable_actions" in beh:
            cfg["enable_actions"] = bool(beh["enable_actions"])
        cfg["applied_template_id"] = t["id"]
        cfg["applied_template_name"] = t["name"]

        await conn.execute(
            "UPDATE projects SET chatbot_config = $1::jsonb, updated_at = now() WHERE id = $2",
            json.dumps(cfg), project_id,
        )

    return ApplyTemplateOut(
        success=True,
        template_id=t["id"],
        template_name=t["name"],
    )


@projects_router.get("/{project_id}/applied-template", response_model=AppliedTemplateOut)
async def get_applied_template(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> AppliedTemplateOut:
    """Return the currently applied template for a project, or nulls if none."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT chatbot_config FROM projects WHERE id = $1", project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")

    raw = row["chatbot_config"]
    cfg: dict = json.loads(raw) if isinstance(raw, str) else (raw or {})
    return AppliedTemplateOut(
        template_id=cfg.get("applied_template_id"),
        template_name=cfg.get("applied_template_name"),
    )


@projects_router.delete("/{project_id}/applied-template")
async def clear_applied_template(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> Response:
    """
    Remove the applied template and revert behavior to the snapshot taken when
    it was first applied.  If no snapshot exists (template applied before this
    feature shipped), only the tracking labels are cleared — behavior fields
    stay where they are, since we have nothing to revert to.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT chatbot_config FROM projects WHERE id = $1", project_id,
        )
        if not row:
            raise HTTPException(404, detail="Project not found")

        raw = row["chatbot_config"]
        cfg: dict = json.loads(raw) if isinstance(raw, str) else (raw or {})

        snapshot = cfg.pop("_pre_template_snapshot", None)
        if isinstance(snapshot, dict):
            # Restore each tracked key: use the snapshot value if it was set, or
            # remove the key entirely if it was None/absent before the template applied.
            for k in _TEMPLATE_KEYS:
                prev = snapshot.get(k)
                if prev is None:
                    cfg.pop(k, None)
                else:
                    cfg[k] = prev

        cfg.pop("applied_template_id", None)
        cfg.pop("applied_template_name", None)

        await conn.execute(
            "UPDATE projects SET chatbot_config = $1::jsonb, updated_at = now() WHERE id = $2",
            json.dumps(cfg), project_id,
        )

    return Response(status_code=204)
