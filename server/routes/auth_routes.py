"""
Auth routes for BotPlexus (Supabase auth).

Supabase handles signup/login on the frontend.
This router provides:
  GET  /api/auth/me                  — validate Supabase JWT, upsert user in our DB,
                                       create default project on first login, return user + project_id.
  PUT  /api/auth/onboarding-complete — mark onboarding wizard as completed for the user.
  GET  /api/auth/debug-token         — dev-only: decode JWT for troubleshooting.
"""
from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from jose import jwt as jose_jwt
from pydantic import BaseModel, Field

from server.auth import TokenData, get_current_user
from server.config import get_settings
from server.database import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


class UserOut(BaseModel):
    id: UUID = Field(..., description="User UUID (from Supabase)", example="550e8400-e29b-41d4-a716-446655440000")
    email: str = Field(..., description="User email address", example="user@example.com")


class MeResponse(BaseModel):
    """Response from /api/auth/me — returned after every login / session restore."""
    user: UserOut = Field(..., description="Authenticated user info")
    default_project_id: UUID | None = Field(None, description="The user's first/default project UUID")
    is_new_user: bool = Field(False, description="True only on the very first login when the user row was just created")
    onboarding_completed: bool = Field(False, description="Whether the user has completed the onboarding wizard")


@router.get("/debug-token")
async def debug_token(request: Request) -> dict:
    """
    Dev-only: decode the Supabase JWT for troubleshooting.

    Disabled by default. To enable in a dev environment set
    ALLOW_DEBUG_ENDPOINTS=true. In production this endpoint always 404s
    regardless of the toggle (refused by the production config validator).
    """
    _settings = get_settings()
    if _settings.environment == "production" or not getattr(_settings, "allow_debug_endpoints", False):
        raise HTTPException(404, detail="Not found")
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return {"error": "no_bearer", "header": auth_header[:40]}
    token = auth_header[len("Bearer "):]
    secret = _settings.supabase_jwt_secret.strip()
    try:
        payload = jose_jwt.decode(token, secret, algorithms=["HS256"], options={"verify_aud": False})
        # Deliberately do NOT echo secret_len — that's a fingerprinting leak.
        return {"ok": True, "sub": payload.get("sub"), "email": payload.get("email"), "exp": payload.get("exp"), "aud": payload.get("aud")}
    except Exception as e:
        try:
            unverified = jose_jwt.get_unverified_claims(token)
            header = jose_jwt.get_unverified_header(token)
        except Exception:
            unverified, header = {}, {}
        return {"ok": False, "error": str(e), "token_prefix": token[:20], "claims": unverified, "header": header}


@router.get("/me", response_model=MeResponse)
async def get_me(
    intent: str | None = Query(
        None,
        description="Sign-in intent. 'login' rejects accounts that don't exist yet "
        "(so social login can't silently register people on the Login page). "
        "'signup' (or no value) creates the account as usual.",
    ),
    current_user: TokenData = Depends(get_current_user),
) -> MeResponse:
    """
    Called by the frontend after every Supabase login or session restore.
    - Upserts the user in our users table (keyed by Supabase UUID).
    - Creates a default project on first login.
    - Returns user info, default_project_id, is_new_user flag, and onboarding status.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        # Login intent: if this Supabase identity has no account in our DB yet,
        # do NOT create one. Supabase OAuth always creates an auth user on first
        # "Continue with Google/GitHub", which would otherwise silently register
        # anyone who clicks the button on the Login page. Reject instead so the
        # frontend can sign them out and show "no account — please sign up".
        # Signup-intent (and unspecified intent, e.g. internal API calls) create
        # the account normally below.
        if intent == "login":
            already_exists = await conn.fetchval(
                "SELECT 1 FROM users WHERE id = $1", current_user.user_id
            )
            if not already_exists:
                raise HTTPException(status_code=403, detail={"code": "not_registered"})

        # Upsert user — INSERT on first login, UPDATE email on subsequent logins.
        # Track is_new_user by checking if the row was just inserted (xmax = 0).
        # username is set to the (globally unique) Supabase user id, NOT the
        # email: the email isn't unique across providers, so if the same person
        # signs in via email and later Google/GitHub (separate identities),
        # username=email would hit the UNIQUE(username) constraint and 500.
        # The id is always unique, so this stays collision-free.
        user_row = await conn.fetchrow(
            """
            INSERT INTO users (id, email, username)
            VALUES ($1, $2, $3)
            ON CONFLICT (id) DO UPDATE SET email = EXCLUDED.email
            RETURNING id, email, onboarding_completed, (xmax = 0) AS is_new_insert
            """,
            current_user.user_id,
            current_user.email,
            str(current_user.user_id),
        )

        # Fetch the user's first project
        project = await conn.fetchrow(
            "SELECT id FROM projects WHERE user_id = $1 ORDER BY created_at ASC LIMIT 1",
            current_user.user_id,
        )

        # Create default project on first login (when no project exists yet)
        is_new_user = bool(user_row.get("is_new_insert", False)) if user_row else False
        if not project:
            is_new_user = True  # no project = definitely first login
            async with conn.transaction():
                project = await conn.fetchrow(
                    "INSERT INTO projects (name, user_id) VALUES ($1, $2) RETURNING id",
                    "My First Project",
                    current_user.user_id,
                )

    if not user_row:
        raise HTTPException(status_code=500, detail="Failed to upsert user")

    onboarding_completed = bool(user_row.get("onboarding_completed", False))

    return MeResponse(
        user=UserOut(id=user_row["id"], email=user_row["email"]),
        default_project_id=project["id"] if project else None,
        is_new_user=is_new_user,
        onboarding_completed=onboarding_completed,
    )


@router.put("/onboarding-complete")
async def complete_onboarding(
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """
    Mark the onboarding wizard as completed for the authenticated user.
    Called by the frontend when the user finishes or skips the onboarding flow.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE users SET onboarding_completed = TRUE WHERE id = $1",
            current_user.user_id,
        )
    return {"ok": True}
