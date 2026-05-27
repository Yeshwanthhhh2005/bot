"""
Tests for server/auth.py — JWT verification and API key auth.
All external calls (JWKS fetch, DB) are mocked.
"""
from __future__ import annotations

import os
import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from jose import jwt as jose_jwt

from server.auth import TokenData, get_current_user, verify_token

# ── Helpers ───────────────────────────────────────────────────────────────────

SECRET = os.environ.get("SUPABASE_JWT_SECRET", "test-jwt-secret-that-is-long-enough")
TEST_USER_ID = str(uuid.UUID("00000000-0000-0000-0000-000000000042"))
TEST_EMAIL = "auth_test@example.com"


def _make_hs256_token(user_id: str = TEST_USER_ID, email: str = TEST_EMAIL,
                      exp: int = 9_999_999_999) -> str:
    return jose_jwt.encode(
        {"sub": user_id, "email": email, "exp": exp},
        SECRET,
        algorithm="HS256",
    )


# ── verify_token tests ────────────────────────────────────────────────────────

async def test_valid_hs256_token():
    """Properly signed HS256 JWT → returns TokenData with correct user_id/email."""
    token = _make_hs256_token()
    result = await verify_token(token)

    assert isinstance(result, TokenData)
    assert result.user_id == uuid.UUID(TEST_USER_ID)
    assert result.email == TEST_EMAIL


async def test_expired_token():
    """Expired JWT → raises HTTPException 401."""
    token = _make_hs256_token(exp=int(time.time()) - 3600)  # expired 1 hour ago
    with pytest.raises(HTTPException) as exc_info:
        await verify_token(token)
    assert exc_info.value.status_code == 401


async def test_malformed_token():
    """Random string that is not a JWT → raises HTTPException 401."""
    with pytest.raises(HTTPException) as exc_info:
        await verify_token("not.a.valid.jwt.token")
    assert exc_info.value.status_code == 401


async def test_token_missing_sub_claim():
    """JWT without 'sub' claim → raises HTTPException 401."""
    token = jose_jwt.encode({"email": TEST_EMAIL, "exp": 9_999_999_999}, SECRET, algorithm="HS256")
    with pytest.raises(HTTPException) as exc_info:
        await verify_token(token)
    assert exc_info.value.status_code == 401


# ── get_current_user tests ────────────────────────────────────────────────────

async def test_missing_auth_header():
    """No credentials at all → raises HTTPException 401."""
    with pytest.raises(HTTPException) as exc_info:
        await get_current_user(credentials=None)
    assert exc_info.value.status_code == 401


async def test_get_current_user_valid_jwt():
    """Valid JWT via get_current_user → returns TokenData."""
    token = _make_hs256_token()
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    result = await get_current_user(credentials=creds)
    assert result.email == TEST_EMAIL


# ── API key tests ─────────────────────────────────────────────────────────────

async def test_api_key_valid():
    """Valid sk-bg- key that matches a DB hash → returns correct TokenData.

    Post-D4: ``_verify_api_key`` reads ``id`` (the api_keys row PK, used to
    key the per-key rate limiter) and ``project_id`` (the bound project, if
    any) in addition to user_id + email. Mock must include all four or the
    rate-limit step raises KeyError.
    """
    import hashlib
    key = "sk-bg-testkey1234567890"
    key_hash = hashlib.sha256(key.encode()).hexdigest()

    fake_row = {
        "id": uuid.uuid4(),
        "user_id": uuid.UUID(TEST_USER_ID),
        "project_id": None,
        "email": TEST_EMAIL,
    }

    mock_conn = MagicMock()
    mock_conn.fetchrow = AsyncMock(return_value=fake_row)
    mock_conn.execute = AsyncMock(return_value="UPDATE 1")
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=mock_conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    mock_pool = MagicMock()
    mock_pool.acquire = MagicMock(return_value=ctx)

    # Per-key rate limit consults get_plan_for_user. Bypass with a high rpm
    # so the limit doesn't fire on a single test request.
    plan_with_high_rpm = {"rate_limit_per_min": 9999}
    with patch("server.database.get_pool", AsyncMock(return_value=mock_pool)), \
         patch("server.usage.get_plan_for_user",
               AsyncMock(return_value=plan_with_high_rpm)):
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=key)
        result = await get_current_user(credentials=creds)

    assert result.user_id == uuid.UUID(TEST_USER_ID)
    assert result.email == TEST_EMAIL


async def test_api_key_invalid():
    """sk-bg- key not in DB → raises HTTPException 401."""
    mock_conn = MagicMock()
    mock_conn.fetchrow = AsyncMock(return_value=None)  # no matching row
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=mock_conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    mock_pool = MagicMock()
    mock_pool.acquire = MagicMock(return_value=ctx)

    with patch("server.database.get_pool", AsyncMock(return_value=mock_pool)):
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="sk-bg-wrongkey")
        with pytest.raises(HTTPException) as exc_info:
            await get_current_user(credentials=creds)

    assert exc_info.value.status_code == 401


async def test_api_key_no_db_pool():
    """DB pool unavailable → raises HTTPException 401."""
    with patch("server.database.get_pool", AsyncMock(side_effect=RuntimeError("no pool"))):
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="sk-bg-anything")
        with pytest.raises(HTTPException) as exc_info:
            await get_current_user(credentials=creds)
    assert exc_info.value.status_code == 401
