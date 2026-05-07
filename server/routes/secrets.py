"""
Workspace secrets management.

Secrets are stored as Fernet ciphertext in workspace_secrets.ciphertext (BYTEA).
The plaintext is NEVER returned to the caller; the read-value endpoint intentionally
does not exist.  Decryption only happens server-side during tool execution.

Routes (all scoped under /api/projects/{project_id}/secrets):
  GET    /          — list secret names (no values)
  POST   /          — encrypt plaintext and store; rejects duplicate names
  DELETE /{name}    — permanently delete a secret
"""
from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from server.auth import TokenData, get_current_user
from server.database import get_pool
from server.permissions import check_project_permission

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/projects/{project_id}/secrets",
    tags=["Workspace Secrets"],
)


# ── Auth helper ────────────────────────────────────────────────────────────────

async def _require_manage(pool, user_id: UUID, project_id: UUID) -> None:
    await check_project_permission(pool, user_id, project_id, "manage_config")


# ── Pydantic models ────────────────────────────────────────────────────────────

class SecretIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_\-]+$")
    value: str = Field(..., min_length=1, max_length=8192)


class SecretNameOut(BaseModel):
    name: str
    created_at: str


# ── Routes ─────────────────────────────────────────────────────────────────────

@router.get("", response_model=list[SecretNameOut])
async def list_secrets(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> list[SecretNameOut]:
    """Return the names of all secrets for the project — no plaintext or ciphertext."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT name, created_at FROM workspace_secrets WHERE project_id = $1 ORDER BY name ASC",
            project_id,
        )
    return [
        SecretNameOut(name=r["name"], created_at=r["created_at"].isoformat())
        for r in rows
    ]


@router.post("", response_model=SecretNameOut, status_code=201)
async def create_secret(
    project_id: UUID,
    body: SecretIn,
    current_user: TokenData = Depends(get_current_user),
) -> SecretNameOut:
    """
    Encrypt *value* and store it.  Raises 409 if a secret with the same name
    already exists — use DELETE then POST to rotate.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)

    from server.crypto.secrets import encrypt
    ciphertext: bytes = encrypt(body.value)

    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """INSERT INTO workspace_secrets (project_id, name, ciphertext)
                   VALUES ($1, $2, $3)
                   RETURNING name, created_at""",
                project_id, body.name, ciphertext,
            )
    except Exception as exc:
        if "unique" in str(exc).lower():
            raise HTTPException(
                409,
                detail=f"A secret named {body.name!r} already exists. Delete it first to rotate.",
            )
        logger.exception("create_secret: DB insert failed for project %s", project_id)
        raise HTTPException(500, detail="Failed to store secret")

    return SecretNameOut(name=row["name"], created_at=row["created_at"].isoformat())


@router.delete("/{name}", status_code=204, response_class=Response)
async def delete_secret(
    project_id: UUID,
    name: str,
    current_user: TokenData = Depends(get_current_user),
) -> Response:
    """Permanently delete a secret by name."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _require_manage(pool, current_user.user_id, project_id)
    async with pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM workspace_secrets WHERE project_id = $1 AND name = $2",
            project_id, name,
        )
    if result == "DELETE 0":
        raise HTTPException(404, detail="Secret not found")
    return Response(status_code=204)
