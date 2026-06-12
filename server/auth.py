"""
Supabase JWT verification for BotPlexus.

Newer Supabase projects sign user access tokens with ES256 (ECDSA).
We verify them using Supabase's JWKS endpoint.
HS256 (legacy) is also supported as fallback.

Exports:
  - TokenData: Pydantic model with user_id (UUID) and email (str)
  - get_current_user: FastAPI Depends — extracts + validates Supabase JWT, raises 401
"""
from __future__ import annotations

import logging
import os
import time
from typing import Optional
from uuid import UUID

import httpx
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from pydantic import BaseModel

from server.config import get_settings
from server.middleware.rate_limit import _api_key_limiter

logger = logging.getLogger(__name__)

_bearer = HTTPBearer(auto_error=False)

# JWKS cache — refreshed every hour. After a fetch failure the cache may go
# stale, but never beyond _JWKS_HARD_MAX_AGE (24h) — past that we refuse to
# verify tokens rather than accept potentially-rotated signing keys.
#
# ``_jwks_fetched_at`` is initialised to the process start time so the very
# first failed fetch doesn't immediately trip the hard-max-age branch
# (giving 401s to every legitimate token on a cold boot where the JWKS
# endpoint is briefly unreachable).
_jwks_keys: list = []
_jwks_fetched_at: float = time.monotonic()
_JWKS_TTL = 3600.0
_JWKS_HARD_MAX_AGE = 24 * 3600.0


class TokenData(BaseModel):
    user_id: UUID
    email: str
    bound_project_id: UUID | None = None  # set only for API-key auth (key scoped to a project)
    is_api_key: bool = False  # True when authenticated via sk-bg- key, False for Supabase JWT


async def _fetch_jwks() -> list:
    """
    Return cached Supabase JWKS public keys, refreshing when stale.

    On fetch failure we keep serving the existing cache, but only up to
    ``_JWKS_HARD_MAX_AGE``. Past that, return an empty list so callers refuse
    the token instead of validating against keys that may have been rotated.
    """
    global _jwks_keys, _jwks_fetched_at
    now = time.monotonic()
    if _jwks_keys and (now - _jwks_fetched_at) < _JWKS_TTL:
        return _jwks_keys

    supabase_url = os.environ.get("VITE_SUPABASE_URL", "").rstrip("/")
    if not supabase_url:
        logger.warning("VITE_SUPABASE_URL not set; cannot fetch JWKS for ES256 verification")
        return _jwks_keys

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{supabase_url}/auth/v1/.well-known/jwks.json")
            resp.raise_for_status()
            data = resp.json()
            _jwks_keys = data.get("keys", [])
            _jwks_fetched_at = now
            logger.info("Supabase JWKS fetched: %d key(s)", len(_jwks_keys))
            return _jwks_keys
    except Exception as exc:
        age = now - _jwks_fetched_at
        if _jwks_keys and age < _JWKS_HARD_MAX_AGE:
            logger.warning(
                "JWKS fetch failed (%s); serving stale cache (age %.0fs)", exc, age
            )
            return _jwks_keys
        logger.error(
            "JWKS fetch failed and cache exceeded hard-max-age (%.0fs > %.0fs); "
            "refusing JWT verification until upstream recovers",
            age,
            _JWKS_HARD_MAX_AGE,
        )
        # Drop stale cache so callers cannot accidentally validate against it.
        _jwks_keys = []
        return []


async def verify_token(token: str) -> TokenData:
    """Verify a Supabase JWT. Supports ES256 (JWKS) and HS256."""
    # Peek at the header to choose verification strategy
    try:
        header = jwt.get_unverified_header(token)
        alg = header.get("alg", "")
    except JWTError as exc:
        logger.warning("JWT header parse failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if alg == "ES256":
        keys = await _fetch_jwks()
        if not keys:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Could not validate credentials (JWKS unavailable)",
                headers={"WWW-Authenticate": "Bearer"},
            )
        last_exc: Exception = RuntimeError("no keys")
        for key in keys:
            try:
                payload = jwt.decode(token, key, algorithms=["ES256"], options={"verify_aud": False})
                user_id_str: str = payload.get("sub", "")
                email: str = payload.get("email", "")
                if not user_id_str:
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Invalid token: missing sub claim",
                        headers={"WWW-Authenticate": "Bearer"},
                    )
                return TokenData(user_id=UUID(user_id_str), email=email)
            except (JWTError, Exception) as exc:
                last_exc = exc
                continue
        logger.warning("ES256 JWT verification failed: %s", last_exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # HS256 fallback (legacy / service tokens). Refused in production when
    # REQUIRE_ASYMMETRIC_JWT=true (recommended default for new deployments).
    _settings = get_settings()
    if _settings.environment == "production" and getattr(_settings, "require_asymmetric_jwt", False):
        # Log the specifics server-side but DO NOT echo the token-format
        # discriminator to the client — return the same generic 401 as
        # every other auth failure to avoid fingerprinting.
        logger.warning(
            "Refused HS256 JWT in production (REQUIRE_ASYMMETRIC_JWT=true). alg=%s",
            alg,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    secret = _settings.supabase_jwt_secret.strip()
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SUPABASE_JWT_SECRET not configured on server",
        )
    try:
        payload = jwt.decode(token, secret, algorithms=["HS256"], options={"verify_aud": False})
        user_id_str = payload.get("sub", "")
        email = payload.get("email", "")
        if not user_id_str:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token: missing sub claim",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return TokenData(user_id=UUID(user_id_str), email=email)
    except JWTError as exc:
        logger.warning("HS256 JWT verification failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


async def _verify_api_key(key: str) -> TokenData:
    """D4: Verify a sk-bg- API key against the database. Updates last_used and enforces rate limit."""
    import hashlib
    from server.database import get_pool
    from server.usage import get_plan_for_user
    key_hash = hashlib.sha256(key.encode()).hexdigest()
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Could not validate credentials")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT ak.id, ak.user_id, ak.project_id, COALESCE(u.email, '') AS email
               FROM api_keys ak
               LEFT JOIN users u ON u.id = ak.user_id
               WHERE ak.key_hash = $1""",
            key_hash,
        )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Per-key rate limiting based on user's plan.
    # MOCK_BILLING bypass mirrors server/usage.py — without it, the dashboard's
    # default free-plan rpm (5) makes any API integration unusable in dev.
    _mock_billing = os.getenv("MOCK_BILLING", "false").lower() in ("1", "true", "yes")
    if _mock_billing:
        rpm = 9999
    else:
        try:
            plan = await get_plan_for_user(pool, row["user_id"])
            rpm = plan.get("rate_limit_per_min", 5)
        except Exception:
            rpm = 5
    allowed, retry_after = await _api_key_limiter.is_allowed(str(row["id"]), rpm)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"API key rate limit exceeded ({rpm} requests/min). Upgrade your plan for a higher limit.",
            headers={"Retry-After": str(retry_after)},
        )

    # Update last_used as a tracked background task — non-blocking but visible
    # in the asyncio task graph (and any failure is logged, not silently swallowed).
    import asyncio as _asyncio_lu

    async def _bump_last_used(_pool, _key_id) -> None:
        try:
            async with _pool.acquire() as _c:
                await _c.execute("UPDATE api_keys SET last_used = now() WHERE id = $1", _key_id)
        except Exception:
            logger.warning("api_key: last_used bump failed for key=%s", _key_id, exc_info=True)

    _asyncio_lu.create_task(_bump_last_used(pool, row["id"]))

    return TokenData(
        user_id=row["user_id"],
        email=row["email"] or "",
        bound_project_id=row["project_id"],
        is_api_key=True,
    )


# Process-local set of user IDs whose `users` row we've already confirmed
# exists, so _ensure_user_row upserts at most once per user per process.
_synced_user_ids: set[UUID] = set()


async def _ensure_user_row(user_id: UUID, email: str) -> None:
    """Best-effort guarantee that the `users` row exists for an authenticated
    caller, so FK-dependent inserts (subscription, default project, …) don't
    crash when an endpoint like /api/billing/usage is hit in the brief window
    *before* /api/auth/me has synced the user. Cached per process; never raises.
    """
    if user_id in _synced_user_ids or not email:
        return
    try:
        from server.database import get_pool

        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO users (id, email, username) VALUES ($1, $2, $3)
                   ON CONFLICT (id) DO NOTHING""",
                user_id, email, str(user_id),
            )
        # Bound the process-local set so it can't grow without limit over a
        # long-running worker's lifetime. Re-syncing a dropped id is a cheap,
        # idempotent no-op (ON CONFLICT DO NOTHING).
        if len(_synced_user_ids) >= 50_000:
            _synced_user_ids.clear()
        _synced_user_ids.add(user_id)
    except Exception:
        logger.warning("ensure_user_row failed for %s", user_id, exc_info=True)


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> TokenData:
    """FastAPI dependency: require a valid Supabase JWT or sk-bg- API key. Raises 401 if missing or invalid."""
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = credentials.credentials
    # D4: API key auth — sk-bg- prefix indicates a BotPlexus API key
    if token.startswith("sk-bg-"):
        return await _verify_api_key(token)
    td = await verify_token(token)
    # Guarantee the users row exists so FK-dependent inserts (subscription,
    # default project) don't race the /api/auth/me sync on a brand-new account.
    await _ensure_user_row(td.user_id, td.email)
    return td


async def require_dashboard_session(
    current_user: TokenData = Depends(get_current_user),
) -> TokenData:
    """Like get_current_user, but rejects API-key auth.

    Use on endpoints that manage credentials, billing, or team membership —
    a leaked sk-bg- key must NOT be able to mint new keys, revoke other keys,
    cancel subscriptions, or invite team members. Those actions require an
    interactive dashboard login (Supabase JWT).
    """
    if current_user.is_api_key:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This endpoint requires a dashboard login. API keys cannot manage credentials or billing.",
        )
    return current_user
