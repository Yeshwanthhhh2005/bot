"""
Custom action management routes — Phase 7.

POST   /api/projects/{project_id}/actions                     — create
GET    /api/projects/{project_id}/actions                     — list
PUT    /api/projects/{project_id}/actions/{action_id}         — update
DELETE /api/projects/{project_id}/actions/{action_id}         — delete
POST   /api/projects/{project_id}/actions/{action_id}/test    — test with sample args
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from server.auth import get_current_user, TokenData
from server.custom_tools import _PLAN_ACTION_LIMITS, _render_template
from server.database import get_pool
from server.permissions import check_project_permission
from server.usage import get_plan_for_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}/actions", tags=["Custom Actions"])


# ── Auth helper ───────────────────────────────────────────────────────────────

def _auth(token: TokenData = Depends(get_current_user)) -> TokenData:
    return token


async def _check(pool, user_id: UUID, project_id: UUID) -> None:
    await check_project_permission(pool, user_id, project_id, "manage_config")


# ── Plan gate ─────────────────────────────────────────────────────────────────

async def _check_action_limit(pool, user_id: UUID, project_id: UUID) -> None:
    plan = await get_plan_for_user(pool, user_id)
    plan_id = plan.get("id", "free") if plan else "free"
    max_actions = _PLAN_ACTION_LIMITS.get(plan_id, 0)
    if max_actions == 0:
        raise HTTPException(403, detail=f"Custom actions require Growth plan or above (current: {plan_id})")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT COUNT(*) FROM custom_actions WHERE project_id = $1 AND active = TRUE",
            project_id,
        )
    count = row[0] if row else 0
    if count >= max_actions:
        raise HTTPException(
            403,
            detail=f"Plan limit reached: {plan_id} allows {max_actions} custom action(s). Upgrade to add more.",
        )


# ── Models ────────────────────────────────────────────────────────────────────

class ActionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: str = Field(..., min_length=1, max_length=1000)
    parameters_schema: dict = Field(default_factory=lambda: {"type": "object", "properties": {}})
    action_type: str = Field("webhook")
    webhook_url: Optional[str] = None
    webhook_method: str = "POST"
    webhook_headers: dict = Field(default_factory=dict)
    webhook_body_template: Optional[str] = None
    integration_id: Optional[str] = None
    integration_action: Optional[str] = None
    integration_config: dict = Field(default_factory=dict)
    require_confirmation: bool = False
    success_message: Optional[str] = None
    error_message: Optional[str] = None


class ActionUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    parameters_schema: Optional[dict] = None
    action_type: Optional[str] = None
    webhook_url: Optional[str] = None
    webhook_method: Optional[str] = None
    webhook_headers: Optional[dict] = None
    webhook_body_template: Optional[str] = None
    integration_id: Optional[str] = None
    integration_action: Optional[str] = None
    integration_config: Optional[dict] = None
    active: Optional[bool] = None
    require_confirmation: Optional[bool] = None
    success_message: Optional[str] = None
    error_message: Optional[str] = None


class TestAction(BaseModel):
    test_arguments: dict = Field(default_factory=dict)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _row_to_dict(row) -> dict:
    return {
        "id": str(row["id"]),
        "project_id": str(row["project_id"]),
        "name": row["name"],
        "description": row["description"],
        "parameters_schema": (
            json.loads(row["parameters_schema"])
            if isinstance(row["parameters_schema"], str)
            else (row["parameters_schema"] or {})
        ),
        "action_type": row["action_type"],
        "webhook_url": row["webhook_url"],
        "webhook_method": row["webhook_method"],
        "webhook_headers": (
            json.loads(row["webhook_headers"])
            if isinstance(row["webhook_headers"], str)
            else (row["webhook_headers"] or {})
        ),
        "webhook_body_template": row["webhook_body_template"],
        "integration_id": row["integration_id"],
        "integration_action": row["integration_action"],
        "integration_config": (
            json.loads(row["integration_config"])
            if isinstance(row["integration_config"], str)
            else (row["integration_config"] or {})
        ),
        "active": row["active"],
        "require_confirmation": row["require_confirmation"],
        "success_message": row["success_message"],
        "error_message": row["error_message"],
        "execution_count": row["execution_count"],
        "last_executed_at": row["last_executed_at"].isoformat() if row["last_executed_at"] else None,
        "created_at": row["created_at"].isoformat() if row["created_at"] else None,
    }


# ── Create ────────────────────────────────────────────────────────────────────

@router.post("", response_model=dict, status_code=201)
async def create_action(
    project_id: UUID,
    body: ActionCreate,
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    await _check(pool, current_user.user_id, project_id)
    await _check_action_limit(pool, current_user.user_id, project_id)

    if body.action_type not in ("webhook", "integration"):
        raise HTTPException(400, detail="action_type must be 'webhook' or 'integration'")
    if body.action_type == "webhook" and not (body.webhook_url or "").strip():
        raise HTTPException(400, detail="webhook_url is required for action_type='webhook'")
    if body.action_type == "integration" and not body.integration_id:
        raise HTTPException(400, detail="integration_id is required for action_type='integration'")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """INSERT INTO custom_actions (
                   project_id, name, description, parameters_schema,
                   action_type, webhook_url, webhook_method, webhook_headers,
                   webhook_body_template, integration_id, integration_action,
                   integration_config, require_confirmation, success_message, error_message
               ) VALUES ($1,$2,$3,$4::jsonb,$5,$6,$7,$8::jsonb,$9,$10,$11,$12::jsonb,$13,$14,$15)
               RETURNING *""",
            project_id,
            body.name,
            body.description,
            json.dumps(body.parameters_schema),
            body.action_type,
            body.webhook_url,
            body.webhook_method,
            json.dumps(body.webhook_headers),
            body.webhook_body_template,
            body.integration_id,
            body.integration_action,
            json.dumps(body.integration_config),
            body.require_confirmation,
            body.success_message,
            body.error_message,
        )
    return _row_to_dict(row)


# ── List ──────────────────────────────────────────────────────────────────────

@router.get("", response_model=list)
async def list_actions(
    project_id: UUID,
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    await _check(pool, current_user.user_id, project_id)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM custom_actions WHERE project_id = $1 ORDER BY created_at ASC",
            project_id,
        )
    return [_row_to_dict(r) for r in rows]


# ── Update ────────────────────────────────────────────────────────────────────

@router.put("/{action_id}", response_model=dict)
async def update_action(
    project_id: UUID,
    action_id: UUID,
    body: ActionUpdate,
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    await _check(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        existing = await conn.fetchrow(
            "SELECT id FROM custom_actions WHERE id = $1 AND project_id = $2",
            action_id, project_id,
        )
    if not existing:
        raise HTTPException(404, detail="Action not found")

    updates: list[str] = []
    params: list[Any] = [action_id]

    def _add(col: str, val: Any, jsonb: bool = False):
        params.append(json.dumps(val) if jsonb and val is not None else val)
        updates.append(f"{col} = ${len(params)}")

    if body.name is not None:          _add("name", body.name)
    if body.description is not None:   _add("description", body.description)
    if body.parameters_schema is not None: _add("parameters_schema", body.parameters_schema, jsonb=True)
    if body.action_type is not None:   _add("action_type", body.action_type)
    if body.webhook_url is not None:   _add("webhook_url", body.webhook_url)
    if body.webhook_method is not None: _add("webhook_method", body.webhook_method)
    if body.webhook_headers is not None: _add("webhook_headers", body.webhook_headers, jsonb=True)
    if body.webhook_body_template is not None: _add("webhook_body_template", body.webhook_body_template)
    if body.integration_id is not None:  _add("integration_id", body.integration_id)
    if body.integration_action is not None: _add("integration_action", body.integration_action)
    if body.integration_config is not None: _add("integration_config", body.integration_config, jsonb=True)
    if body.active is not None:          _add("active", body.active)
    if body.require_confirmation is not None: _add("require_confirmation", body.require_confirmation)
    if body.success_message is not None: _add("success_message", body.success_message)
    if body.error_message is not None:   _add("error_message", body.error_message)

    if not updates:
        raise HTTPException(400, detail="Nothing to update")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"UPDATE custom_actions SET {', '.join(updates)} WHERE id = $1 RETURNING *",
            *params,
        )
    return _row_to_dict(row)


# ── Delete ────────────────────────────────────────────────────────────────────

@router.delete("/{action_id}", status_code=204)
async def delete_action(
    project_id: UUID,
    action_id: UUID,
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    await _check(pool, current_user.user_id, project_id)
    async with pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM custom_actions WHERE id = $1 AND project_id = $2",
            action_id, project_id,
        )
    if result == "DELETE 0":
        raise HTTPException(404, detail="Action not found")


# ── Test ──────────────────────────────────────────────────────────────────────

@router.post("/{action_id}/test", response_model=dict)
async def test_action(
    project_id: UUID,
    action_id: UUID,
    body: TestAction,
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """Execute the action with test arguments; return raw response details."""
    await _check(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT * FROM custom_actions WHERE id = $1 AND project_id = $2",
            action_id, project_id,
        )
    if not row:
        raise HTTPException(404, detail="Action not found")

    t0 = time.monotonic()

    if row["action_type"] == "webhook":
        import httpx
        url = (row["webhook_url"] or "").strip()
        if not url:
            raise HTTPException(400, detail="Webhook URL is not configured")

        method = (row["webhook_method"] or "POST").upper()
        raw_headers = row["webhook_headers"]
        headers: dict = json.loads(raw_headers) if isinstance(raw_headers, str) else (raw_headers or {})
        headers.setdefault("Content-Type", "application/json")

        template = row["webhook_body_template"]
        if template:
            try:
                rendered = _render_template(template, body.test_arguments)
                payload = json.loads(rendered)
            except Exception as e:
                payload = body.test_arguments
        else:
            payload = body.test_arguments

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.request(method, url, json=payload, headers=headers)
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            try:
                resp_body = resp.json()
            except Exception:
                resp_body = resp.text[:2000]
            return {
                "success": resp.status_code < 400,
                "response_code": resp.status_code,
                "response_body": resp_body,
                "execution_time_ms": elapsed_ms,
            }
        except Exception as e:
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            return {
                "success": False,
                "response_code": None,
                "response_body": str(e),
                "execution_time_ms": elapsed_ms,
            }

    elif row["action_type"] == "integration":
        from server.custom_tools import _execute_integration
        try:
            result = await _execute_integration(pool, row, body.test_arguments)
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            return {
                "success": result.get("success", False),
                "response_code": None,
                "response_body": result,
                "execution_time_ms": elapsed_ms,
            }
        except Exception as e:
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            return {
                "success": False,
                "response_code": None,
                "response_body": str(e),
                "execution_time_ms": elapsed_ms,
            }

    raise HTTPException(400, detail=f"Unknown action_type: {row['action_type']}")
