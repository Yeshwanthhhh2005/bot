"""
Phase D3: API key management.

POST /api/keys       — generate a new key (returned in full only once)
GET  /api/keys       — list keys (prefix only, never full key)
DELETE /api/keys/{id}— revoke a key
"""
from __future__ import annotations

import hashlib
import logging
import os
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from server.audit import log_audit
from server.auth import TokenData, require_dashboard_session
from server.database import get_pool
from server.usage import check_api_key_limit

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/keys", tags=["api_keys"])

_PREFIX = "sk-bg-"
_KEY_BYTES = 32


def _generate_key() -> str:
    return _PREFIX + os.urandom(_KEY_BYTES).hex()


def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class KeyOut(BaseModel):
    id: UUID
    name: str
    key_prefix: str
    project_id: UUID | None
    created_at: str
    last_used: str | None


class KeyCreated(BaseModel):
    id: UUID
    name: str
    key: str  # full key — returned only on creation
    key_prefix: str


class CreateKeyIn(BaseModel):
    # Bug 3 fix: enforce name bounds server-side (frontend already does 1-50).
    name: str = Field(default="My API Key", min_length=1, max_length=100)
    project_id: UUID | None = None


@router.post("", response_model=KeyCreated)
async def create_key(
    body: CreateKeyIn,
    current_user: TokenData = Depends(require_dashboard_session),
) -> KeyCreated:
    """Generate a new API key. The full key is shown only once.

    Requires a dashboard login (Supabase JWT). API keys cannot mint new keys —
    that would let a leaked key persist after revocation.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    if body.project_id:
        async with pool.acquire() as conn:
            proj = await conn.fetchrow(
                "SELECT id FROM projects WHERE id=$1 AND user_id=$2", body.project_id, current_user.user_id
            )
        if not proj:
            raise HTTPException(404, detail="Project not found")

    key = _generate_key()
    key_hash = _hash_key(key)
    prefix = key[:len(_PREFIX) + 8]  # e.g. "sk-bg-abcd1234"

    # Bug 4 fix: limit check + INSERT in one transaction with FOR UPDATE on the
    # user row, so two concurrent POSTs from the same user can't both pass the
    # cap check before either inserts.
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("SELECT 1 FROM users WHERE id = $1 FOR UPDATE", current_user.user_id)
            await check_api_key_limit(pool, current_user.user_id)
            row = await conn.fetchrow(
                """INSERT INTO api_keys (user_id, project_id, key_hash, key_prefix, name)
                   VALUES ($1, $2, $3, $4, $5) RETURNING id""",
                current_user.user_id, body.project_id, key_hash, prefix, body.name,
            )

    # Bug 5 fix: audit-log the creation so revocations + creations are traceable.
    import asyncio as _asyncio_a
    _asyncio_a.create_task(log_audit(
        pool,
        user_id=current_user.user_id,
        project_id=body.project_id,
        action="api_key.created",
        resource_type="api_key",
        resource_id=str(row["id"]),
        details={"name": body.name, "prefix": prefix},
    ))

    return KeyCreated(id=row["id"], name=body.name, key=key, key_prefix=prefix)


@router.get("", response_model=list[KeyOut])
async def list_keys(current_user: TokenData = Depends(require_dashboard_session)) -> list[KeyOut]:
    """List all API keys for the current user (prefix only, never full key).

    Requires a dashboard login. A leaked key shouldn't be able to enumerate
    your other keys for fingerprinting.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, name, key_prefix, project_id, created_at, last_used FROM api_keys WHERE user_id=$1 ORDER BY created_at DESC",
            current_user.user_id,
        )
    return [
        KeyOut(
            id=r["id"],
            name=r["name"],
            key_prefix=r["key_prefix"],
            project_id=r["project_id"],
            created_at=r["created_at"].isoformat(),
            last_used=r["last_used"].isoformat() if r["last_used"] else None,
        )
        for r in rows
    ]


@router.delete("/{key_id}", status_code=204, response_class=Response)
async def revoke_key(
    key_id: UUID,
    current_user: TokenData = Depends(require_dashboard_session),
) -> Response:
    """Revoke (delete) an API key. Requires a dashboard login."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM api_keys WHERE id=$1 AND user_id=$2", key_id, current_user.user_id
        )
    if int(result.split()[-1]) == 0:
        raise HTTPException(404, detail="Key not found")

    # Bug 5 fix: audit-log the revocation.
    import asyncio as _asyncio_b
    _asyncio_b.create_task(log_audit(
        pool,
        user_id=current_user.user_id,
        project_id=None,
        action="api_key.revoked",
        resource_type="api_key",
        resource_id=str(key_id),
        details={},
    ))

    return Response(status_code=204)
