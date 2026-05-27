"""
Tests for the public widget endpoints.

GET  /api/widget/config?project_id= — returns appearance config fields
POST /api/widget/query              — returns answer; 404 for unknown project; 429 on rate limit
"""
from __future__ import annotations

import math
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from server.auth import TokenData, get_current_user
from server.main import app

# ── Constants ─────────────────────────────────────────────────────────────────

TEST_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000042")
TEST_PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
FAKE_EMBEDDING = [math.sin(i * 0.01) for i in range(1536)]

_FREE_PLAN = {
    "id": "free", "name": "Free", "query_limit": 100, "document_limit": 3,
    "project_limit": 1, "max_file_size_mb": 5, "max_api_keys": 0,
    "max_scrape_pages": 0, "rate_limit_per_min": 5, "allow_streaming": False,
    "allow_handoff": False, "allow_export": False, "allow_remove_branding": False,
    "allow_custom_css": False, "allow_url_scraping": False,
    "analytics_level": "basic", "themes_available": "limited",
    "support_level": "none", "price_usd_cents": 0, "price_inr_paise": 0,
}


# ── Pool helpers ──────────────────────────────────────────────────────────────

def _make_conn(fetchrow_side_effect=None, fetch_return=None):
    conn = MagicMock()
    if fetchrow_side_effect is not None:
        conn.fetchrow = AsyncMock(side_effect=fetchrow_side_effect)
    else:
        conn.fetchrow = AsyncMock(return_value=None)
    conn.fetch = AsyncMock(return_value=fetch_return or [])
    conn.execute = AsyncMock(return_value="UPDATE 1")
    conn.fetchval = AsyncMock(return_value=None)
    return conn


def _make_pool(conn):
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)
    return pool


# ── Widget config tests ───────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_widget_config_returns_correct_fields(async_client: AsyncClient):
    """GET /api/widget/config returns bot_name, theme_color, welcome_message."""
    widget_cfg = {
        "bot_name": "SupportBot",
        "theme_color": "#ff0000",
        "welcome_message": "Hello! How can I help?",
    }
    # Endpoint now SELECTs handoff_enabled + handoff_triggers as well so it can
    # compute the handoff_available flag — the mock row needs those columns
    # (default off / empty for tests that don't care).
    conn = _make_conn(fetchrow_side_effect=[
        {
            "widget_config": widget_cfg, "chatbot_config": {},
            "handoff_enabled": False, "handoff_triggers": [],
        },
    ])
    pool = _make_pool(conn)

    with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.widget_public.get_plan_for_user", AsyncMock(return_value=_FREE_PLAN)), \
         patch("server.cache.widget_config_cache.get", return_value=None), \
         patch("server.cache.widget_config_cache.set", return_value=None):
        response = await async_client.get(
            f"/api/widget/config?project_id={TEST_PROJECT_ID}"
        )

    assert response.status_code == 200
    data = response.json()
    assert data["bot_name"] == "SupportBot"
    assert data["theme_color"] == "#ff0000"
    assert data["welcome_message"] == "Hello! How can I help?"
    # Free plan + toggle off → handoff_available must be false.
    assert data["handoff_available"] is False


@pytest.mark.asyncio
async def test_widget_config_unknown_project_returns_404(async_client: AsyncClient):
    """GET /api/widget/config for an unknown project returns 404."""
    conn = _make_conn(fetchrow_side_effect=[None])  # project not found
    pool = _make_pool(conn)

    with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
         patch("server.cache.widget_config_cache.get", return_value=None):
        response = await async_client.get(
            f"/api/widget/config?project_id={TEST_PROJECT_ID}"
        )

    assert response.status_code == 404


# ── Widget query tests ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_widget_query_returns_answer(async_client: AsyncClient):
    """POST /api/widget/query returns a JSON answer for a valid question."""
    session_id = uuid.uuid4()
    message_id = uuid.uuid4()

    # Owner row must carry every column the widget route reads.
    owner_row = {
        "user_id": TEST_USER_ID,
        "chatbot_config": {},
        "allowed_origins": [],
        "bot_type": "rag",
        "identity_secret": "",
        "agentic_model": "gpt-4o-mini",
        "strict_rules": True,
    }
    conn = _make_conn(fetchrow_side_effect=[owner_row])
    pool = _make_pool(conn)

    process_result = {
        "answer": "This is the test answer.",
        "session_id": session_id,
        "message_id": message_id,
        "low_confidence": False,
        "suggested_topics": [],
        "action_taken": None,
    }

    from server.middleware.rate_limit import _ip_limiter

    with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.widget_public.get_rate_limit_for_user", AsyncMock(return_value=60)), \
         patch.object(_ip_limiter, "is_allowed", AsyncMock(return_value=(True, 0))), \
         patch("server.routes.widget_public.check_query_limit", AsyncMock()), \
         patch("server.routes.widget_public.increment_query_usage", AsyncMock()), \
         patch("server.cache.query_cache.get", return_value=None), \
         patch("server.cache.query_cache.set", return_value=None), \
         patch("server.channels.pipeline.process_query", AsyncMock(return_value=process_result)):
        response = await async_client.post(
            "/api/widget/query",
            json={
                "question": "What are your business hours?",
                "project_id": str(TEST_PROJECT_ID),
            },
        )

    assert response.status_code == 200
    data = response.json()
    assert data["answer"] == "This is the test answer."


@pytest.mark.asyncio
async def test_widget_query_invalid_project_returns_404(async_client: AsyncClient):
    """POST /api/widget/query with an unknown project_id returns 404."""
    conn = _make_conn(fetchrow_side_effect=[None])  # owner row not found
    pool = _make_pool(conn)

    from server.middleware.rate_limit import _ip_limiter

    with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
         patch.object(_ip_limiter, "is_allowed", AsyncMock(return_value=(True, 0))), \
         patch("server.cache.query_cache.get", return_value=None):
        response = await async_client.post(
            "/api/widget/query",
            json={"question": "Hello?", "project_id": str(TEST_PROJECT_ID)},
        )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_widget_query_rate_limit_returns_429(async_client: AsyncClient):
    """POST /api/widget/query returns 429 when the IP rate limit is exceeded.

    The owner_row SELECT reads ``allowed_origins`` (added during the embed
    audit) — the mock must include it or the route 500s on KeyError before
    the rate-limit check runs.
    """
    conn = _make_conn(fetchrow_side_effect=[
        {"user_id": TEST_USER_ID, "chatbot_config": {}, "allowed_origins": []},
    ])
    pool = _make_pool(conn)

    from server.middleware.rate_limit import _ip_limiter

    with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.widget_public.get_rate_limit_for_user", AsyncMock(return_value=5)), \
         patch.object(_ip_limiter, "is_allowed", AsyncMock(return_value=(False, 60))), \
         patch("server.cache.query_cache.get", return_value=None):
        response = await async_client.post(
            "/api/widget/query",
            json={"question": "What is the price?", "project_id": str(TEST_PROJECT_ID)},
        )

    assert response.status_code == 429
