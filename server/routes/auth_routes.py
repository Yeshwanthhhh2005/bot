"""
Auth routes for BotGPT (Supabase auth).

Supabase handles signup/login on the frontend.
This router only provides:
  GET /api/auth/me — validate Supabase JWT, upsert user in our DB,
                     create default project on first login, return user + project_id.
"""
from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from jose import jwt as jose_jwt
from pydantic import BaseModel

from server.auth import TokenData, get_current_user
from server.config import get_settings
from server.database import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class UserOut(BaseModel):
    id: UUID
    email: str


class MeResponse(BaseModel):
    user: UserOut
    default_project_id: UUID | None = None


@router.get("/debug-token")
async def debug_token(request: Request) -> dict:
    """Temporary: decode the token — disabled in production (A4)."""
    if get_settings().environment == "production":
        raise HTTPException(404, detail="Not found")
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return {"error": "no_bearer", "header": auth_header[:40]}
    token = auth_header[len("Bearer "):]
    secret = get_settings().supabase_jwt_secret.strip()
    try:
        payload = jose_jwt.decode(token, secret, algorithms=["HS256"], options={"verify_aud": False})
        return {"ok": True, "sub": payload.get("sub"), "email": payload.get("email"), "exp": payload.get("exp"), "aud": payload.get("aud")}
    except Exception as e:
        # Try to decode header/claims without verification so we can see the token structure
        try:
            unverified = jose_jwt.get_unverified_claims(token)
            header = jose_jwt.get_unverified_header(token)
        except Exception:
            unverified, header = {}, {}
        return {"ok": False, "error": str(e), "token_prefix": token[:20], "claims": unverified, "header": header, "secret_len": len(secret)}


@router.get("/me", response_model=MeResponse)
async def get_me(current_user: TokenData = Depends(get_current_user)) -> MeResponse:
    """
    Called by the frontend after every Supabase login/session restore.
    - Upserts the user in our users table (keyed by Supabase UUID).
    - Creates a default project on first login.
    - Returns user info + default_project_id for the frontend to store.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        # Upsert user — insert on first login, update email on subsequent logins.
        # username = email (legacy column; now nullable after Supabase migration).
        user_row = await conn.fetchrow(
            """
            INSERT INTO users (id, email, username)
            VALUES ($1, $2, $2)
            ON CONFLICT (id) DO UPDATE SET email = EXCLUDED.email
            RETURNING id, email
            """,
            current_user.user_id,
            current_user.email,
        )

        # Fetch the user's first project
        project = await conn.fetchrow(
            "SELECT id FROM projects WHERE user_id = $1 ORDER BY created_at ASC LIMIT 1",
            current_user.user_id,
        )

        # Create default project on first login
        if not project:
            async with conn.transaction():
                project = await conn.fetchrow(
                    "INSERT INTO projects (name, user_id) VALUES ($1, $2) RETURNING id",
                    "My First Project",
                    current_user.user_id,
                )

    if not user_row:
        raise HTTPException(status_code=500, detail="Failed to upsert user")

    return MeResponse(
        user=UserOut(id=user_row["id"], email=user_row["email"]),
        default_project_id=project["id"] if project else None,
    )
