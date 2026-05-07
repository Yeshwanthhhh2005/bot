"""
Workspace guardrails management.

Guardrails are regex-based block/warn rules checked before every agentic model call.

Routes (all scoped under /api/projects/{project_id}/guardrails):
  GET    /          — list all guardrails
  POST   /          — create a guardrail
  PATCH  /{id}      — update fields
  DELETE /{id}      — hard delete
"""
from __future__ import annotations

import logging
import re
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator

from server.auth import TokenData, get_current_user
from server.database import get_pool
from server.permissions import check_project_permission

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/projects/{project_id}/guardrails",
    tags=["Workspace Guardrails"],
)


async def _require_manage(pool, user_id: UUID, project_id: UUID) -> None:
    await check_project_permission(pool, user_id, project_id, "manage_config")


class GuardrailIn(BaseModel):
    pattern: str = Field(..., min_length=1, max_length=1000)
    action: str = Field(..., pattern="^(block|warn)$")
    response_text: str = Field(
        default="I cannot help with that.", min_length=1, max_length=2000
    )

    @field_validator("pattern")
    @classmethod
    def _valid_regex(cls, v: str) -> str:
        try:
            re.compile(v)
        except re.error as exc:
            raise ValueError(f"Invalid regex pattern: {exc}") from exc
        return v


class GuardrailUpdate(BaseModel):
    pattern: Optional[str] = Field(default=None, min_length=1, max_length=1000)
    action: Optional[str] = Field(default=None, pattern="^(block|warn)$")
    response_text: Optional[str] = Field(default=None, min_length=1, max_length=2000)

    @field_validator("pattern")
    @classmethod
    def _valid_regex(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            try:
                re.compile(v)
            except re.error as exc:
                raise ValueError(f"Invalid regex pattern: {exc}") from exc
        return v


class GuardrailOut(BaseModel):
    id: UUID
    project_id: UUID
    pattern: str
    action: str
    response_text: str
    created_at: str


def _row_to_out(r) -> GuardrailOut:
    return GuardrailOut(
        id=r["id"],
        project_id=r["project_id"],
        pattern=r["pattern"],
        action=r["action"],
        response_text=r["response_text"],
        created_at=r["created_at"].isoformat(),
    )


@router.get("", response_model=list[GuardrailOut])
async def list_guardrails(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> list[GuardrailOut]:
    """Return all guardrails for the project, oldest first."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, project_id, pattern, action, response_text, created_at
               FROM workspace_guardrails
               WHERE project_id = $1
               ORDER BY created_at ASC""",
            project_id,
        )
    return [_row_to_out(r) for r in rows]


@router.post("", response_model=GuardrailOut, status_code=201)
async def create_guardrail(
    project_id: UUID,
    body: GuardrailIn,
    current_user: TokenData = Depends(get_current_user),
) -> GuardrailOut:
    """Create a new guardrail for the project."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """INSERT INTO workspace_guardrails (project_id, pattern, action, response_text)
               VALUES ($1, $2, $3, $4)
               RETURNING id, project_id, pattern, action, response_text, created_at""",
            project_id, body.pattern, body.action, body.response_text,
        )
    return _row_to_out(row)


@router.patch("/{guardrail_id}", response_model=GuardrailOut)
async def update_guardrail(
    project_id: UUID,
    guardrail_id: UUID,
    body: GuardrailUpdate,
    current_user: TokenData = Depends(get_current_user),
) -> GuardrailOut:
    """Update one or more fields of a guardrail."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)

    updates: list[str] = []
    values: list = []
    idx = 1

    def _add(col: str, val) -> None:
        nonlocal idx
        updates.append(f"{col} = ${idx}")
        values.append(val)
        idx += 1

    if body.pattern is not None:
        _add("pattern", body.pattern)
    if body.action is not None:
        _add("action", body.action)
    if body.response_text is not None:
        _add("response_text", body.response_text)

    if not updates:
        raise HTTPException(400, detail="No fields to update")

    values.extend([project_id, guardrail_id])
    sql = (
        f"UPDATE workspace_guardrails SET {', '.join(updates)} "
        f"WHERE project_id = ${idx} AND id = ${idx + 1} "
        "RETURNING id, project_id, pattern, action, response_text, created_at"
    )
    async with pool.acquire() as conn:
        row = await conn.fetchrow(sql, *values)
    if not row:
        raise HTTPException(404, detail="Guardrail not found")
    return _row_to_out(row)


@router.delete("/{guardrail_id}", status_code=204, response_class=Response)
async def delete_guardrail(
    project_id: UUID,
    guardrail_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> Response:
    """Permanently delete a guardrail."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)
    async with pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM workspace_guardrails WHERE project_id = $1 AND id = $2",
            project_id, guardrail_id,
        )
    if result == "DELETE 0":
        raise HTTPException(404, detail="Guardrail not found")
    return Response(status_code=204)
