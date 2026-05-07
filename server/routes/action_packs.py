"""
Action Packs API — install/uninstall pre-built tool bundles.

GET    /api/projects/{project_id}/action-packs
    List all available packs + connection and install status for this project.

POST   /api/projects/{project_id}/action-packs/{pack_id}/install
    Install selected actions from a pack as workspace_tools rows.
    Body: {"action_names": ["lookup_customer_by_email", ...]}  (omit = install all)

DELETE /api/projects/{project_id}/action-packs/{pack_id}/uninstall
    Remove all workspace_tools created by this pack.
"""
from __future__ import annotations

import json
import logging
from typing import Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from server.auth import TokenData, get_current_user
from server.database import get_pool
from server.routes.projects import check_project_permission

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}/action-packs", tags=["action-packs"])


# ── Helpers ────────────────────────────────────────────────────────────────────

def _pack_registry():
    from server.action_packs import PACK_REGISTRY
    return PACK_REGISTRY


async def _is_integration_connected(pool, project_id: UUID, integration_id: str) -> bool:
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT id FROM channel_connections WHERE project_id=$1 AND channel=$2 AND status='active'",
                project_id, integration_id,
            )
        return row is not None
    except Exception:
        return False


async def _installed_tool_names(pool, project_id: UUID, pack_id: str) -> list[str]:
    """Return names of workspace_tools installed from this pack."""
    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT name FROM workspace_tools WHERE project_id=$1 AND spec->>'pack'=$2",
                project_id, pack_id,
            )
        return [r["name"] for r in rows]
    except Exception:
        return []


# ── Models ─────────────────────────────────────────────────────────────────────

class InstallBody(BaseModel):
    action_names: Optional[list[str]] = None  # None = install all


# ── Routes ─────────────────────────────────────────────────────────────────────

@router.get("")
async def list_action_packs(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> list[dict]:
    """Return all available packs with connection and install status."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "read")

    registry = _pack_registry()
    result = []
    for pack_id, mod in registry.items():
        connected = await _is_integration_connected(pool, project_id, mod.INTEGRATION_ID)
        installed = await _installed_tool_names(pool, project_id, pack_id)
        result.append({
            "id": pack_id,
            "name": mod.PACK_NAME,
            "description": mod.PACK_DESCRIPTION,
            "integration_id": mod.INTEGRATION_ID,
            "icon": mod.ICON,
            "is_connected": connected,
            "is_installed": len(installed) > 0,
            "installed_tools": installed,
            "actions": [
                {
                    "name": t.name,
                    "description": t.description,
                    "category": t.category,
                    "requires_confirmation": t.requires_confirmation,
                }
                for t in mod.ACTIONS
            ],
        })
    return result


@router.post("/{pack_id}/install")
async def install_pack(
    project_id: UUID,
    pack_id: str,
    body: InstallBody,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Install actions from an action pack as workspace_tools rows."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    registry = _pack_registry()
    mod = registry.get(pack_id)
    if not mod:
        raise HTTPException(404, detail=f"Action pack '{pack_id}' not found")

    # Integration must be connected
    connected = await _is_integration_connected(pool, project_id, mod.INTEGRATION_ID)
    if not connected:
        raise HTTPException(
            400,
            detail=f"Integration '{mod.INTEGRATION_ID}' is not connected. Connect it in the Integrations page first.",
        )

    # Filter actions
    actions_to_install = mod.ACTIONS
    if body.action_names is not None:
        name_set = set(body.action_names)
        actions_to_install = [a for a in mod.ACTIONS if a.name in name_set]

    installed: list[str] = []
    skipped: list[str] = []

    for action in actions_to_install:
        spec = json.dumps({"pack": pack_id, "action": action.name})
        input_schema = json.dumps(action.input_schema)
        try:
            async with pool.acquire() as conn:
                existing = await conn.fetchrow(
                    "SELECT id FROM workspace_tools WHERE project_id=$1 AND name=$2",
                    project_id, action.name,
                )
                if existing:
                    skipped.append(action.name)
                    continue
                await conn.execute(
                    """INSERT INTO workspace_tools
                       (id, project_id, name, description, kind, spec, input_schema, requires_confirmation, enabled)
                       VALUES ($1, $2, $3, $4, 'builtin', $5::jsonb, $6::jsonb, $7, TRUE)""",
                    uuid4(), project_id, action.name, action.description,
                    spec, input_schema, action.requires_confirmation,
                )
            installed.append(action.name)
        except Exception as exc:
            logger.warning("action_packs: install failed for %s/%s: %s", pack_id, action.name, exc)
            skipped.append(action.name)

    return {
        "pack_id": pack_id,
        "installed": installed,
        "skipped": skipped,
        "message": f"Installed {len(installed)} tool(s) from {mod.PACK_NAME}.",
    }


@router.delete("/{pack_id}/uninstall", status_code=204, response_class=Response)
async def uninstall_pack(
    project_id: UUID,
    pack_id: str,
    current_user: TokenData = Depends(get_current_user),
) -> Response:
    """Remove all workspace_tools belonging to this pack."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    registry = _pack_registry()
    if pack_id not in registry:
        raise HTTPException(404, detail=f"Action pack '{pack_id}' not found")

    try:
        async with pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM workspace_tools WHERE project_id=$1 AND spec->>'pack'=$2",
                project_id, pack_id,
            )
    except Exception as exc:
        logger.warning("action_packs: uninstall failed for %s: %s", pack_id, exc)
        raise HTTPException(500, detail="Failed to uninstall pack tools")

    return Response(status_code=204)
