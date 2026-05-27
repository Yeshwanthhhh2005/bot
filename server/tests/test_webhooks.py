"""
Tests for webhook management endpoints.

POST /api/projects/{project_id}/webhooks            — HTTPS validation, SSRF block
POST /api/projects/{project_id}/webhooks/{id}/test  — fires outbound HTTP request
"""
from __future__ import annotations

import socket
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from server.auth import TokenData, get_current_user
from server.main import app

# ── Constants ─────────────────────────────────────────────────────────────────

TEST_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000042")
TEST_PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
WEBHOOK_ID = uuid.UUID("bbbbbbbb-0000-0000-0000-000000000002")
FAKE_TOKEN_DATA = TokenData(user_id=TEST_USER_ID, email="test@example.com")

_VALID_TRIGGER = "on_handoff"   # a known trigger type from _ALLOWED_TRIGGERS


# ── Auth override ─────────────────────────────────────────────────────────────

def _auth_override():
    return FAKE_TOKEN_DATA


@pytest.fixture(autouse=True)
def override_auth():
    app.dependency_overrides[get_current_user] = _auth_override
    yield
    app.dependency_overrides.pop(get_current_user, None)


# ── Pool helpers ──────────────────────────────────────────────────────────────

def _make_conn(fetchrow_side_effect=None, fetchrow_return=None):
    conn = MagicMock()
    if fetchrow_side_effect is not None:
        conn.fetchrow = AsyncMock(side_effect=fetchrow_side_effect)
    else:
        conn.fetchrow = AsyncMock(return_value=fetchrow_return)
    conn.execute = AsyncMock(return_value="INSERT 1")
    conn.fetch = AsyncMock(return_value=[])
    return conn


def _make_pool(conn):
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)
    return pool


# ── URL validation unit tests ─────────────────────────────────────────────────

def test_create_webhook_requires_https(auth_headers: dict):
    """_validate_webhook_in raises 400 when webhook_url uses plain HTTP."""
    from fastapi import HTTPException
    from server.routes.webhooks import _validate_webhook_in, WebhookIn

    body = WebhookIn(
        name="Test",
        trigger_type=_VALID_TRIGGER,
        webhook_url="http://example.com/hook",   # plain HTTP — should be rejected
        webhook_method="POST",
    )
    with pytest.raises(HTTPException) as exc_info:
        _validate_webhook_in(body)

    assert exc_info.value.status_code == 400
    assert "https" in exc_info.value.detail.lower()


def test_create_webhook_blocks_private_ip(auth_headers: dict):
    """validate_outbound_url raises 400 for a webhook URL resolving to a private IP."""
    from fastapi import HTTPException
    from server.url_validation import validate_outbound_url

    # Patch socket.getaddrinfo so the private IP is returned deterministically
    fake_resolution = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1", 0))]

    with patch("server.url_validation.socket.getaddrinfo", return_value=fake_resolution):
        with pytest.raises(HTTPException) as exc_info:
            validate_outbound_url("https://internal.corp/hook")

    assert exc_info.value.status_code == 400
    assert "private" in exc_info.value.detail.lower() or "reserved" in exc_info.value.detail.lower()


def test_create_webhook_blocks_localhost():
    """validate_outbound_url raises 400 for localhost webhook URLs."""
    from fastapi import HTTPException
    from server.url_validation import validate_outbound_url

    with pytest.raises(HTTPException) as exc_info:
        validate_outbound_url("https://localhost/hook")

    assert exc_info.value.status_code == 400


# ── Webhook test-fire endpoint ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_webhook_test_fires_outbound_request(async_client: AsyncClient, auth_headers: dict):
    """POST /webhooks/{id}/test sends HTTP POST to the webhook URL and returns success."""
    from datetime import datetime, timezone

    webhook_row = {
        "webhook_url": "https://hooks.example.com/notify",
        "webhook_method": "POST",
        "webhook_headers": {},
    }
    conn = _make_conn(fetchrow_side_effect=[
        {"id": TEST_PROJECT_ID},   # _assert_project_owner check
        webhook_row,               # webhook row lookup
    ])
    pool = _make_pool(conn)

    # Post-hardening, the route uses ``safe_request`` from server.tools.safe_http
    # (which wraps httpx.AsyncClient.stream with SSRF + body-size guards).
    # Patching httpx.AsyncClient directly no longer captures the call — patch
    # ``safe_request`` instead and return an httpx-like response object.
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.is_success = True

    with patch("server.routes.webhooks.get_pool", AsyncMock(return_value=pool)), \
         patch("server.url_validation.socket.getaddrinfo",
               return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]), \
         patch("server.tools.safe_http.safe_request",
               AsyncMock(return_value=mock_response)):
        response = await async_client.post(
            f"/api/projects/{TEST_PROJECT_ID}/webhooks/{WEBHOOK_ID}/test",
            headers=auth_headers,
        )

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["status_code"] == 200
