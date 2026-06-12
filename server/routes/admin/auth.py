"""Admin Console auth: login, 2FA verification, /me, logout."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field

from server.admin_auth import (
    AdminCaller,
    audit_log,
    client_ip,
    decode_token,
    get_admin_caller,
    issue_access_token,
    issue_pending_token,
    verify_password,
    verify_totp,
)
from server.database import get_pool
from server.middleware.rate_limit import SlidingWindowLimiter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/auth", tags=["admin-auth"])

# Brute-force protection for the highest-privilege surface in the system.
# Keyed by client IP over a 5-minute window. The admin console is low-traffic
# (a handful of operators) so a tight cap is safe and still defeats credential
# / TOTP guessing — neither endpoint is covered by the global RateLimitMiddleware.
_ADMIN_AUTH_WINDOW_SECONDS = 300
_ADMIN_LOGIN_MAX_PER_WINDOW = 10
_ADMIN_2FA_MAX_PER_WINDOW = 10
_admin_login_limiter = SlidingWindowLimiter(
    window_secs=_ADMIN_AUTH_WINDOW_SECONDS, key_prefix="rl:admin-login"
)
_admin_2fa_limiter = SlidingWindowLimiter(
    window_secs=_ADMIN_AUTH_WINDOW_SECONDS, key_prefix="rl:admin-2fa"
)


async def _enforce_admin_auth_rate_limit(
    limiter: SlidingWindowLimiter, bucket: str, limit: int
) -> None:
    """Raise 429 when the per-IP attempt limit for an admin auth step is hit."""
    allowed, retry_after = await limiter.is_allowed(bucket, limit)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many attempts. Please wait and try again.",
            headers={"Retry-After": str(retry_after)},
        )


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=200)


class Verify2FAIn(BaseModel):
    pending_token: str
    code: str = Field(..., min_length=6, max_length=8)


class AdminOut(BaseModel):
    id: UUID
    email: str
    name: str
    role: str
    twofa_enabled: bool
    last_login_at: Optional[str] = None


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v)


@router.post("/login")
async def login(body: LoginIn, request: Request) -> dict:
    """Step 1: email + password.

    Returns:
        * If 2FA off: {access_token, expires_in, admin}
        * If 2FA on : {needs_2fa: true, pending_token}

    Same 401 response for every credential failure to avoid email enumeration.
    """
    await _enforce_admin_auth_rate_limit(
        _admin_login_limiter, f"ip:{client_ip(request)}", _ADMIN_LOGIN_MAX_PER_WINDOW
    )
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT id, email, COALESCE(admin_display_name, email) AS name,
                      admin_role, admin_password_hash, admin_2fa_enabled,
                      admin_totp_secret, admin_last_login_at
               FROM users
               WHERE LOWER(email) = LOWER($1) AND admin_role IS NOT NULL""",
            body.email,
        )

    # Constant-ish work even when no row: still hash-compare against a dummy
    # so the timing-leak doesn't reveal "no such admin"
    if not row:
        verify_password(body.password, "$2b$12$" + "0" * 53)
        logger.warning("admin login miss email=%s ip=%s", body.email, client_ip(request))
        raise HTTPException(401, detail="Invalid credentials")

    if not row["admin_password_hash"] or not verify_password(body.password, row["admin_password_hash"]):
        logger.warning("admin login wrong-password email=%s ip=%s", body.email, client_ip(request))
        raise HTTPException(401, detail="Invalid credentials")

    admin_id: UUID = row["id"]
    role = row["admin_role"]

    if row["admin_2fa_enabled"]:
        pending = issue_pending_token(admin_id, role)
        logger.info("admin login: 2FA required email=%s ip=%s", body.email, client_ip(request))
        return {"needs_2fa": True, "pending_token": pending}

    # 2FA off — issue access token now
    token, ttl = issue_access_token(admin_id, role)
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE users SET admin_last_login_at = now() WHERE id = $1",
            admin_id,
        )
    logger.info("admin login ok email=%s ip=%s", body.email, client_ip(request))
    return {
        "access_token": token,
        "expires_in": ttl,
        "admin": AdminOut(
            id=admin_id,
            email=row["email"],
            name=row["name"],
            role=role,
            twofa_enabled=False,
            last_login_at=_iso(row["admin_last_login_at"]),
        ).model_dump(),
    }


@router.post("/verify-2fa")
async def verify_2fa(body: Verify2FAIn, request: Request) -> dict:
    """Step 2: exchange pending_token + TOTP code for an access token."""
    await _enforce_admin_auth_rate_limit(
        _admin_2fa_limiter, f"ip:{client_ip(request)}", _ADMIN_2FA_MAX_PER_WINDOW
    )
    payload = decode_token(body.pending_token, expect_kind="pending")
    try:
        admin_id = UUID(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise HTTPException(401, detail="Malformed pending token") from exc

    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT id, email, COALESCE(admin_display_name, email) AS name,
                      admin_role, admin_totp_secret, admin_2fa_enabled,
                      admin_last_login_at
               FROM users
               WHERE id = $1 AND admin_role IS NOT NULL""",
            admin_id,
        )
    if not row or not row["admin_2fa_enabled"] or not row["admin_totp_secret"]:
        raise HTTPException(401, detail="2FA not configured")

    if not verify_totp(row["admin_totp_secret"], body.code):
        logger.warning("admin 2FA fail email=%s ip=%s", row["email"], client_ip(request))
        raise HTTPException(401, detail="Invalid 2FA code")

    token, ttl = issue_access_token(admin_id, row["admin_role"])
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE users SET admin_last_login_at = now() WHERE id = $1",
            admin_id,
        )
    logger.info("admin 2FA ok email=%s ip=%s", row["email"], client_ip(request))
    return {
        "access_token": token,
        "expires_in": ttl,
        "admin": AdminOut(
            id=admin_id,
            email=row["email"],
            name=row["name"],
            role=row["admin_role"],
            twofa_enabled=True,
            last_login_at=_iso(row["admin_last_login_at"]),
        ).model_dump(),
    }


@router.get("/me")
async def me(caller: AdminCaller = Depends(get_admin_caller)) -> AdminOut:
    """Return the currently authenticated admin (for session restore on FE)."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT admin_2fa_enabled, admin_last_login_at FROM users WHERE id = $1",
            caller.id,
        )
    return AdminOut(
        id=caller.id,
        email=caller.email,
        name=caller.name,
        role=caller.role,
        twofa_enabled=bool(row["admin_2fa_enabled"]) if row else False,
        last_login_at=_iso(row["admin_last_login_at"]) if row else None,
    )


@router.post("/logout")
async def logout(caller: AdminCaller = Depends(get_admin_caller)) -> dict:
    """Server-side logout is currently best-effort (stateless JWT).

    We still record it in the audit log so leaks/anomalies are observable.
    A future enhancement could maintain a JTI denylist in Redis.
    """
    await audit_log(caller, action="Admin logged out", target_type="system")
    return {"ok": True}
