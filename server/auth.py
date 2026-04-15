"""
Supabase JWT verification for BotGPT.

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

# JWKS cache — refreshed every hour
_jwks_keys: list = []
_jwks_fetched_at: float = 0.0
_JWKS_TTL = 3600.0


class TokenData(BaseModel):
    user_id: UUID
    email: str
    bound_project_id: UUID | None = None  # set only for API-key auth (key scoped to a project)


async def _fetch_jwks() -> list:
    """Return cached Supabase JWKS public keys, refreshing when stale."""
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
        logger.warning("Failed to fetch Supabase JWKS: %s", exc)
        return _jwks_keys  # return stale cache if available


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

    # HS256 fallback (legacy / service tokens)
    secret = get_settings().supabase_jwt_secret.strip()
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

    # Per-key rate limiting based on user's plan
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

    # Update last_used (fire-and-forget)
    try:
        async with pool.acquire() as conn:
            await conn.execute("UPDATE api_keys SET last_used = now() WHERE id = $1", row["id"])
    except Exception:
        pass

    return TokenData(
        user_id=row["user_id"],
        email=row["email"] or "",
        bound_project_id=row["project_id"],
    )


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
    # D4: API key auth — sk-bg- prefix indicates a BotGPT API key
    if token.startswith("sk-bg-"):
        return await _verify_api_key(token)
    return await verify_token(token)
