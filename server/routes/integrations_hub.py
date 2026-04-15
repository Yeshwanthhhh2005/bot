"""
Pre-built integrations hub routes — Phase 7.

GET    /api/integrations/available                            — list all integrations (public)
GET    /api/projects/{project_id}/integrations                — list connected integrations
POST   /api/projects/{project_id}/integrations/connect        — connect + auto-create actions
DELETE /api/projects/{project_id}/integrations/{integration_id}/disconnect — remove
"""
from __future__ import annotations

import json
import logging
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from server.auth import get_current_user, TokenData
from server.database import get_pool
from server.permissions import check_project_permission

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Integrations Hub"])


# ── Auth helper ───────────────────────────────────────────────────────────────

def _auth(token: TokenData = Depends(get_current_user)) -> TokenData:
    return token


async def _check(pool, user_id: UUID, project_id: UUID) -> None:
    await check_project_permission(pool, user_id, project_id, "manage_config")


# ── Available integrations (public — no auth needed) ─────────────────────────

@router.get("/api/integrations/available", response_model=list)
async def list_available():
    """Return all integration definitions (names, descriptions, auth fields, actions)."""
    from server.integrations.registry import INTEGRATIONS
    result = []
    for iid, meta in INTEGRATIONS.items():
        safe_fields = [
            {k: v for k, v in f.items()}
            for f in meta.get("auth_fields", [])
        ]
        result.append({
            "id": iid,
            "name": meta["name"],
            "description": meta["description"],
            "icon": meta.get("icon", iid),
            "auth_type": meta.get("auth_type", "api_key"),
            "auth_fields": safe_fields,
            "actions": [
                {
                    "id": aid,
                    "name": adef["name"],
                    "description": adef["description"],
                }
                for aid, adef in meta.get("actions", {}).items()
            ],
        })
    return result


# ── Connect ───────────────────────────────────────────────────────────────────

class ConnectBody(BaseModel):
    integration_id: str
    credentials: dict


@router.post("/api/projects/{project_id}/integrations/connect", response_model=dict)
async def connect_integration(
    project_id: UUID,
    body: ConnectBody,
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """
    Validate credentials, store them, and auto-create custom_actions for each
    action the integration supports.
    """
    await _check(pool, current_user.user_id, project_id)

    from server.integrations.registry import INTEGRATIONS, test_credentials

    iid = body.integration_id.lower().strip()
    meta = INTEGRATIONS.get(iid)
    if not meta:
        raise HTTPException(400, detail=f"Unknown integration: {iid}")

    # Validate credentials
    test_result = await test_credentials(iid, body.credentials)
    if not test_result.get("ok"):
        raise HTTPException(400, detail=f"Credential validation failed: {test_result.get('error', 'unknown error')}")

    # Store credentials in channel_connections (channel field holds integration_id)
    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO channel_connections (project_id, channel, config, status)
               VALUES ($1, $2, $3::jsonb, 'active')
               ON CONFLICT (project_id, channel)
               DO UPDATE SET config = EXCLUDED.config, status = 'active', updated_at = now()""",
            project_id, iid, json.dumps(body.credentials),
        )

        # Auto-create (or reactivate) a custom_action for each integration action
        actions_created = []
        for action_id, action_def in meta.get("actions", {}).items():
            existing = await conn.fetchrow(
                """SELECT id FROM custom_actions
                   WHERE project_id = $1 AND integration_id = $2 AND integration_action = $3""",
                project_id, iid, action_id,
            )
            if existing:
                # Reactivate and refresh config
                await conn.execute(
                    """UPDATE custom_actions
                       SET active = TRUE, integration_config = $1::jsonb,
                           name = $2, description = $3,
                           parameters_schema = $4::jsonb
                       WHERE id = $5""",
                    json.dumps(body.credentials),
                    action_def["name"],
                    action_def["description"],
                    json.dumps(action_def.get("parameters", {"type": "object", "properties": {}})),
                    existing["id"],
                )
            else:
                await conn.execute(
                    """INSERT INTO custom_actions (
                           project_id, name, description, parameters_schema,
                           action_type, integration_id, integration_action,
                           integration_config, active
                       ) VALUES ($1,$2,$3,$4::jsonb,'integration',$5,$6,$7::jsonb,TRUE)""",
                    project_id,
                    action_def["name"],
                    action_def["description"],
                    json.dumps(action_def.get("parameters", {"type": "object", "properties": {}})),
                    iid,
                    action_id,
                    json.dumps(body.credentials),
                )
            actions_created.append(action_def["name"])

    return {
        "connected": True,
        "integration_id": iid,
        "actions_created": actions_created,
    }


# ── List connected ────────────────────────────────────────────────────────────

@router.get("/api/projects/{project_id}/integrations", response_model=list)
async def list_connected(
    project_id: UUID,
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """List all integrations connected for this project."""
    await _check(pool, current_user.user_id, project_id)

    from server.integrations.registry import INTEGRATIONS

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT channel, status, created_at, updated_at
               FROM channel_connections
               WHERE project_id = $1 AND channel != 'slack' AND channel != 'whatsapp'
                 AND status != 'disconnected'""",
            project_id,
        )

    result = []
    for row in rows:
        iid = row["channel"]
        meta = INTEGRATIONS.get(iid)
        if meta is None:
            continue
        result.append({
            "integration_id": iid,
            "name": meta["name"],
            "description": meta["description"],
            "icon": meta.get("icon", iid),
            "status": row["status"],
            "connected_at": row["created_at"].isoformat() if row["created_at"] else None,
            "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
        })
    return result


# ── Disconnect ────────────────────────────────────────────────────────────────

@router.delete("/api/projects/{project_id}/integrations/{integration_id}/disconnect", response_model=dict)
async def disconnect_integration(
    project_id: UUID,
    integration_id: str,
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """Remove credentials and deactivate all related custom_actions."""
    await _check(pool, current_user.user_id, project_id)

    iid = integration_id.lower().strip()
    async with pool.acquire() as conn:
        await conn.execute(
            """UPDATE channel_connections
               SET status = 'disconnected', config = '{}', updated_at = now()
               WHERE project_id = $1 AND channel = $2""",
            project_id, iid,
        )
        await conn.execute(
            """UPDATE custom_actions
               SET active = FALSE, integration_config = '{}'
               WHERE project_id = $1 AND integration_id = $2""",
            project_id, iid,
        )

    return {"connected": False, "integration_id": iid}
