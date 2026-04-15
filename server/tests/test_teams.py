"""
Tests for team management endpoints.

POST   /api/projects/{project_id}/team/invite      — invite creates pending member
POST   /api/team/accept-invite/{invite_token}      — accept activates membership
POST   /api/projects/{project_id}/team/invite      — viewer blocked (403)
DELETE /api/projects/{project_id}/team/{member_id} — owner cannot be removed (400)
"""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from server.auth import TokenData, get_current_user
from server.main import app

# ── Constants ─────────────────────────────────────────────────────────────────

TEST_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000042")
TEST_EMAIL = "test@example.com"
TEST_PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
MEMBER_ID = uuid.UUID("aaaaaaaa-0000-0000-0000-000000000001")
FAKE_TOKEN_DATA = TokenData(user_id=TEST_USER_ID, email=TEST_EMAIL)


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


# ── Tests ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_invite_creates_pending_member(async_client: AsyncClient, auth_headers: dict):
    """POST /team/invite → 200, response has status='pending' and invite_url."""
    conn = _make_conn(fetchrow_side_effect=[
        {"user_id": TEST_USER_ID},    # _get_project_owner_id
        None,                          # duplicate-invite check (no existing invite)
        {"name": "My Project"},        # project name for invite email
    ])
    pool = _make_pool(conn)

    with patch("server.routes.teams.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.teams.check_project_permission", AsyncMock(return_value="owner")), \
         patch("server.routes.teams.check_team_member_limit", AsyncMock(return_value=None)), \
         patch("server.routes.teams.log_audit", AsyncMock(return_value=None)), \
         patch("server.routes.teams.send_email", AsyncMock(return_value=None)), \
         patch("server.routes.teams.render_team_invite",
               return_value=("You're invited!", "<html>...</html>")):
        response = await async_client.post(
            f"/api/projects/{TEST_PROJECT_ID}/team/invite",
            json={"email": "newmember@example.com", "role": "editor"},
            headers=auth_headers,
        )

    assert response.status_code == 200
    data = response.json()
    assert data["email"] == "newmember@example.com"
    assert data["role"] == "editor"
    assert data["status"] == "pending"
    assert "/invite/" in data["invite_url"]


@pytest.mark.asyncio
async def test_accept_invite_activates_membership(async_client: AsyncClient, auth_headers: dict):
    """POST /api/team/accept-invite/{token} → 200 with project_id, role."""
    invite_token = "valid-invite-token-xyz"
    invite_row = {
        "id": MEMBER_ID,
        "project_id": TEST_PROJECT_ID,
        "email": TEST_EMAIL,        # matches logged-in user's email
        "role": "editor",
        "status": "pending",
        "project_name": "My Project",
    }
    conn = _make_conn(fetchrow_return=invite_row)
    pool = _make_pool(conn)

    with patch("server.routes.teams.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.teams.log_audit", AsyncMock(return_value=None)):
        response = await async_client.post(
            f"/api/team/accept-invite/{invite_token}",
            headers=auth_headers,
        )

    assert response.status_code == 200
    data = response.json()
    assert data["role"] == "editor"
    assert data["project_name"] == "My Project"
    assert str(data["project_id"]) == str(TEST_PROJECT_ID)


@pytest.mark.asyncio
async def test_viewer_blocked_from_managing_team(async_client: AsyncClient, auth_headers: dict):
    """A viewer team member gets 403 when attempting to invite someone."""
    other_owner_id = uuid.uuid4()   # project is owned by someone else
    conn = _make_conn(fetchrow_side_effect=[
        {"user_id": other_owner_id},   # check_project_permission: project owner ≠ test user
        {"role": "viewer"},            # check_project_permission: test user is a viewer
    ])
    pool = _make_pool(conn)

    # Do NOT patch check_project_permission — we want it to raise 403 naturally
    with patch("server.routes.teams.get_pool", AsyncMock(return_value=pool)):
        response = await async_client.post(
            f"/api/projects/{TEST_PROJECT_ID}/team/invite",
            json={"email": "anyone@example.com", "role": "viewer"},
            headers=auth_headers,
        )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_owner_cannot_be_removed(async_client: AsyncClient, auth_headers: dict):
    """DELETE /team/{member_id} returns 400 when target member is the project owner."""
    # The member being deleted has the same user_id as the project owner
    owner_id = uuid.uuid4()
    conn = _make_conn(fetchrow_side_effect=[
        {"user_id": owner_id, "email": "owner@example.com"},  # get member row
        {"user_id": owner_id},                                  # _get_project_owner_id
    ])
    pool = _make_pool(conn)

    with patch("server.routes.teams.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.teams.check_project_permission", AsyncMock(return_value="owner")), \
         patch("server.routes.teams.log_audit", AsyncMock(return_value=None)):
        response = await async_client.delete(
            f"/api/projects/{TEST_PROJECT_ID}/team/{MEMBER_ID}",
            headers=auth_headers,
        )

    assert response.status_code == 400
    assert "owner" in response.json()["detail"].lower()
