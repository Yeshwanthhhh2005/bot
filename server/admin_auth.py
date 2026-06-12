"""
Admin Console authentication + RBAC.

Independent from the user-facing Supabase JWT path (server/auth.py). The
admin console lives at admin.botgpt.com and never accepts Supabase tokens.

Two-step login (when 2FA is enabled):
    1) POST /api/admin/auth/login   {email, password}
       → returns either an access token (2FA off) or a short-lived
         "pending_token" (2FA on)
    2) POST /api/admin/auth/verify-2fa  {pending_token, code}
       → returns the full access token

Tokens are signed HS256 with ``ADMIN_JWT_SECRET`` (env). They include the
admin's ID, role, and a "kind" claim (``pending`` vs ``access``) so a
pending token can't be reused as a session token.

The ``audit_log()`` helper writes one row to ``admin_audit_log`` per
state-changing call. Use it from every PATCH/POST/DELETE handler.
"""
from __future__ import annotations

import logging
import os
import secrets
import time
from typing import Literal, Optional
from uuid import UUID

import pyotp
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel

from server.database import get_pool

logger = logging.getLogger(__name__)

AdminRole = Literal["super_admin", "support_admin", "finance_admin", "analytics_admin"]
ALL_ROLES: tuple[AdminRole, ...] = ("super_admin", "support_admin", "finance_admin", "analytics_admin")

_pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")
_bearer = HTTPBearer(auto_error=False)

# Token lifetimes
_ACCESS_TTL_SECONDS = 60 * 60 * 8        # 8 hours
_PENDING_TTL_SECONDS = 5 * 60             # 5 minutes — must finish 2FA quickly


# ── secret resolution ─────────────────────────────────────────────────────────

def _admin_secret() -> str:
    """Resolve the admin JWT signing secret. Lazy so tests can patch env."""
    s = os.environ.get("ADMIN_JWT_SECRET", "").strip()
    if s:
        return s

    # ADMIN_JWT_SECRET not set. Derive a STABLE secret from SUPABASE_JWT_SECRET
    # so every uvicorn worker (WEB_CONCURRENCY>1) and every restart agree on the
    # same signing key. Without this, each worker minted its own random key, so
    # an access token issued by worker A failed validation on worker B ~half the
    # time behind the load balancer — the intermittent "fetch failed" that
    # plagued the admin console. SUPABASE_JWT_SECRET is required + validated in
    # production (see config.validate_production_config), so this path is always
    # deterministic there.
    base = (os.environ.get("SUPABASE_JWT_SECRET", "") or "").strip()
    if base:
        import hashlib as _hl
        import hmac as _hm
        if not getattr(_admin_secret, "_warned_derived", False):
            logger.warning(
                "ADMIN_JWT_SECRET is not set; deriving a stable admin signing key "
                "from SUPABASE_JWT_SECRET. Set a dedicated ADMIN_JWT_SECRET in the "
                "environment for clean key separation."
            )
            _admin_secret._warned_derived = True  # type: ignore[attr-defined]
        return _hm.new(base.encode(), b"botplexus-admin-jwt-v1", _hl.sha256).hexdigest()

    # Dev-only last resort: a process-local random key. This is NOT stable across
    # workers or restarts; only reached when neither ADMIN_JWT_SECRET nor
    # SUPABASE_JWT_SECRET is configured (i.e. local dev).
    global _DEV_FALLBACK_SECRET
    try:
        return _DEV_FALLBACK_SECRET  # type: ignore[name-defined]
    except NameError:
        _DEV_FALLBACK_SECRET = secrets.token_urlsafe(48)
        logger.warning(
            "Neither ADMIN_JWT_SECRET nor SUPABASE_JWT_SECRET is set; using a "
            "random in-process admin key. Admin sessions won't survive restarts "
            "or span multiple workers. Set ADMIN_JWT_SECRET in .env."
        )
        return _DEV_FALLBACK_SECRET


# ── password hashing ──────────────────────────────────────────────────────────

def hash_password(plaintext: str) -> str:
    """Bcrypt-hash a password. Returns the encoded hash (includes salt+cost)."""
    return _pwd_ctx.hash(plaintext)


def verify_password(plaintext: str, hashed: str) -> bool:
    try:
        return _pwd_ctx.verify(plaintext, hashed)
    except Exception:  # malformed hash, etc.
        return False


# ── TOTP ──────────────────────────────────────────────────────────────────────

def generate_totp_secret() -> str:
    return pyotp.random_base32()


def verify_totp(secret: str, code: str) -> bool:
    if not secret or not code:
        return False
    try:
        totp = pyotp.TOTP(secret)
        # valid_window=1 → accept the previous + next 30s window too (clock drift)
        return totp.verify(code.strip(), valid_window=1)
    except Exception:
        return False


def totp_provisioning_uri(secret: str, email: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name="BotPlexus Admin")


# ── JWT issuance ──────────────────────────────────────────────────────────────

def _issue(kind: Literal["access", "pending"], admin_id: UUID, role: AdminRole, ttl: int) -> str:
    now = int(time.time())
    payload = {
        "kind": kind,
        "sub": str(admin_id),
        "role": role,
        "iat": now,
        "exp": now + ttl,
        # Per-token jti so we could revoke individual sessions in the future
        "jti": secrets.token_hex(16),
    }
    return jwt.encode(payload, _admin_secret(), algorithm="HS256")


def issue_access_token(admin_id: UUID, role: AdminRole) -> tuple[str, int]:
    return _issue("access", admin_id, role, _ACCESS_TTL_SECONDS), _ACCESS_TTL_SECONDS


def issue_pending_token(admin_id: UUID, role: AdminRole) -> str:
    return _issue("pending", admin_id, role, _PENDING_TTL_SECONDS)


def decode_token(token: str, expect_kind: Literal["access", "pending"]) -> dict:
    """Decode + validate a token. Raises 401 on any failure."""
    try:
        payload = jwt.decode(token, _admin_secret(), algorithms=["HS256"])
    except JWTError as exc:
        logger.warning("admin token decode failed: %s", exc)
        raise HTTPException(401, detail="Invalid or expired token") from exc
    if payload.get("kind") != expect_kind:
        raise HTTPException(401, detail="Wrong token kind")
    return payload


# ── auth dependency: extract caller from Authorization header ─────────────────

class AdminCaller(BaseModel):
    id: UUID
    email: str
    name: str
    role: AdminRole


async def _load_admin(admin_id: UUID) -> AdminCaller:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT id, email, COALESCE(admin_display_name, email) AS name, admin_role
               FROM users
               WHERE id = $1 AND admin_role IS NOT NULL""",
            admin_id,
        )
    if not row:
        raise HTTPException(401, detail="Admin account not found or revoked")
    return AdminCaller(
        id=row["id"],
        email=row["email"],
        name=row["name"] or row["email"],
        role=row["admin_role"],
    )


async def get_admin_caller(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> AdminCaller:
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_token(credentials.credentials, "access")
    try:
        admin_id = UUID(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise HTTPException(401, detail="Malformed token") from exc
    return await _load_admin(admin_id)


def require_roles(*allowed: AdminRole):
    """Dependency factory: gates an endpoint to one or more admin roles.

    Super admins always pass regardless of the allowlist.
    """
    allowed_set = set(allowed)

    async def _dep(caller: AdminCaller = Depends(get_admin_caller)) -> AdminCaller:
        if caller.role == "super_admin":
            return caller
        if caller.role not in allowed_set:
            raise HTTPException(403, detail="Insufficient role")
        return caller

    return _dep


def require_super_admin():
    return require_roles("super_admin")


# ── audit log writer ──────────────────────────────────────────────────────────

async def audit_log(
    caller: AdminCaller,
    *,
    action: str,
    target_type: str,
    target_id: Optional[str] = None,
    target_label: Optional[str] = None,
    detail: Optional[str] = None,
) -> None:
    """Append a single row to admin_audit_log. Never raises — failures only log."""
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO admin_audit_log (
                    admin_id, admin_name, admin_role,
                    action, target_type, target_id, target_label, detail
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8)""",
                caller.id, caller.name, caller.role,
                action, target_type, target_id, target_label, detail,
            )
    except Exception:
        logger.warning("audit_log write failed action=%s target=%s/%s",
                       action, target_type, target_id, exc_info=True)


def client_ip(request: Request) -> str:
    """Best-effort client IP for audit logging. Trusts X-Forwarded-For only
    when the proxy is configured upstream (mirrors how rate_limit reads it)."""
    fwd = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return fwd or (request.client.host if request.client else "unknown")
