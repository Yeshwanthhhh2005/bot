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
from server.templates import get_all_templates, get_template

router = APIRouter(prefix="/api/templates", tags=["templates"])
projects_router = APIRouter(prefix="/api/projects", tags=["templates"])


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
    """
    t = get_template(template_id)
    if not t:
        raise HTTPException(404, detail="Template not found")

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    # Verify ownership
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id FROM projects WHERE id = $1 AND user_id = $2",
            project_id, current_user.user_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")

    beh = t["behavior"]

    async with pool.acquire() as conn:
        # Read existing chatbot_config JSONB so we only overwrite relevant fields
        row = await conn.fetchrow(
            "SELECT chatbot_config FROM projects WHERE id = $1 AND user_id = $2",
            project_id, current_user.user_id,
        )
        raw = row["chatbot_config"] if row else None
        cfg: dict = json.loads(raw) if isinstance(raw, str) else (raw or {})

        # Map template behavior fields → chatbot_config JSONB keys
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
        cfg["enable_actions"] = beh.get("enable_actions", False)
        cfg["applied_template_id"] = t["id"]
        cfg["applied_template_name"] = t["name"]

        await conn.execute(
            "UPDATE projects SET chatbot_config = $1::jsonb, updated_at = now() WHERE id = $2 AND user_id = $3",
            json.dumps(cfg), project_id, current_user.user_id,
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

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT chatbot_config FROM projects WHERE id = $1 AND user_id = $2",
            project_id, current_user.user_id,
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
    """Remove the applied template record from a project's chatbot config."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT chatbot_config FROM projects WHERE id = $1 AND user_id = $2",
            project_id, current_user.user_id,
        )
        if not row:
            raise HTTPException(404, detail="Project not found")

        raw = row["chatbot_config"]
        cfg: dict = json.loads(raw) if isinstance(raw, str) else (raw or {})
        cfg.pop("applied_template_id", None)
        cfg.pop("applied_template_name", None)

        await conn.execute(
            "UPDATE projects SET chatbot_config = $1::jsonb, updated_at = now() WHERE id = $2 AND user_id = $3",
            json.dumps(cfg), project_id, current_user.user_id,
        )

    return Response(status_code=204)
