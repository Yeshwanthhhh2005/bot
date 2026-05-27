"""
Tests for POST /api/query, POST /api/chat, and POST /api/widget/query routes.
All external dependencies (auth, DB, OpenAI) are mocked.
"""
from __future__ import annotations

import asyncio
import math
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from server.auth import TokenData, get_current_user
from server.main import app

# ── Shared fixtures ───────────────────────────────────────────────────────────

TEST_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000042")
TEST_PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
FAKE_TOKEN_DATA = TokenData(user_id=TEST_USER_ID, email="query_test@example.com")

FAKE_EMBEDDING = [math.sin(i * 0.01) for i in range(1536)]


def _auth_override():
    return FAKE_TOKEN_DATA


@pytest.fixture(autouse=True)
def override_auth():
    app.dependency_overrides[get_current_user] = _auth_override
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _make_project_row(cfg: dict | None = None):
    return {
        "id": uuid.UUID("00000000-0000-0000-0000-000000000001"),
        "user_id": TEST_USER_ID,  # required by check_project_permission
        "chatbot_config": cfg or {},
        "widget_config": {"bot_name": "TestBot"},
    }


def _make_chunk_rows():
    return [
        {"text": "Relevant info about the question.", "filename": "doc.txt", "similarity": 0.8},
        {"text": "More relevant context here.", "filename": "doc.txt", "similarity": 0.75},
    ]


def _build_mock_pool(project_row=None, chunk_rows=None):
    """Pool whose conn.fetchrow returns project config and conn.fetch returns chunks."""
    session_row = {"id": uuid.uuid4()}
    project_row = project_row or _make_project_row()
    chunk_rows = chunk_rows or _make_chunk_rows()

    conn = MagicMock()
    # Ownership check row needs user_id (Phase 5 RBAC).
    ownership_row = {"id": TEST_PROJECT_ID, "user_id": TEST_USER_ID, "role": "owner"}
    conn.fetchrow = AsyncMock(side_effect=[
        ownership_row,            # ownership check (RBAC)
        project_row,              # project config
        session_row,              # session creation
        session_row, session_row, session_row,  # padding for extra reads
    ])
    conn.fetch = AsyncMock(side_effect=[
        [],            # history fetch (empty for new session)
        chunk_rows,    # chunk retrieval
    ])
    conn.execute = AsyncMock(return_value="INSERT 1")

    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)

    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)
    return pool


# ── /api/query tests ──────────────────────────────────────────────────────────

async def test_query_basic(async_client: AsyncClient):
    """POST /api/query with a question → 200 with answer and sources."""
    pool = _build_mock_pool()

    with patch("server.routes.query.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.query.get_embeddings_batch", AsyncMock(return_value=[FAKE_EMBEDDING])), \
         patch("server.routes.query.async_openai") as mock_ai:

        msg = MagicMock(); msg.content = "This is the test answer."
        choice = MagicMock(); choice.message = msg
        resp = MagicMock(); resp.choices = [choice]
        mock_ai.chat.completions.create = AsyncMock(return_value=resp)

        response = await async_client.post(
            "/api/query",
            json={"question": "What is BotGPT?", "project_id": str(TEST_PROJECT_ID)},
            headers={"Authorization": "Bearer fake"},
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert "answer" in body
    assert isinstance(body["answer"], str)
    assert len(body["answer"]) > 0


async def test_query_empty_question(async_client: AsyncClient):
    """POST with empty question → 422 validation error."""
    response = await async_client.post(
        "/api/query",
        json={"question": "", "project_id": str(TEST_PROJECT_ID)},
        headers={"Authorization": "Bearer fake"},
    )
    assert response.status_code == 422


async def test_query_no_project_uses_default(async_client: AsyncClient):
    """POST without project_id → looks up default project (or 404 if none)."""
    conn = MagicMock()
    # fetchrow returns None → no default project → 404
    conn.fetchrow = AsyncMock(return_value=None)
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)

    with patch("server.routes.query.get_pool", AsyncMock(return_value=pool)):
        response = await async_client.post(
            "/api/query",
            json={"question": "Hello?"},
            headers={"Authorization": "Bearer fake"},
        )

    assert response.status_code == 404


async def test_chat_alias(async_client: AsyncClient):
    """/api/chat is an alias for /api/query — should behave identically."""
    pool = _build_mock_pool()

    with patch("server.routes.query.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.query.get_embeddings_batch", AsyncMock(return_value=[FAKE_EMBEDDING])), \
         patch("server.routes.query.async_openai") as mock_ai:

        msg = MagicMock(); msg.content = "Chat alias answer."
        choice = MagicMock(); choice.message = msg
        resp = MagicMock(); resp.choices = [choice]
        mock_ai.chat.completions.create = AsyncMock(return_value=resp)

        response = await async_client.post(
            "/api/chat",
            json={"question": "Is /api/chat working?", "project_id": str(TEST_PROJECT_ID)},
            headers={"Authorization": "Bearer fake"},
        )

    assert response.status_code == 200


# ── /api/widget/query tests ───────────────────────────────────────────────────

def _build_widget_pool():
    """Mock pool for widget query (no auth check, different flow)."""
    session_row = {"id": uuid.uuid4()}
    msg_row = {"id": uuid.uuid4()}
    proj_row = {
        "widget_config": {"bot_name": "WidgetBot"},
        "chatbot_config": {},
        # Post-hardening columns the widget route reads:
        "user_id": TEST_USER_ID,
        "allowed_origins": [],
        "bot_type": "rag",
        "identity_secret": "",
        "agentic_model": "gpt-4o-mini",
        "strict_rules": True,
        "per_customer_hourly_limit": 30,
        "pii_mode": "off",
        "moderation_level": "off",
    }
    budget_row = {"query_limit": 500, "query_count": 0}

    conn = MagicMock()
    # Post-hardening: route reads the owner_row (user_id + allowed_origins)
    # FIRST for the per-IP rate-limit gate, then the project config row,
    # then session creation.
    conn.fetchrow = AsyncMock(side_effect=[
        proj_row,      # owner_row (user_id + allowed_origins)
        proj_row,      # project config
        budget_row,    # budget check
        None,          # session validation (new session)
        session_row,   # session creation
        msg_row,       # assistant message insert
        proj_row, proj_row, proj_row,  # padding
    ])
    conn.fetch = AsyncMock(side_effect=[
        [],                    # history (empty)
        _make_chunk_rows(),    # chunk retrieval
        [],                    # analytics sim query
    ])
    conn.execute = AsyncMock(return_value="INSERT 1")

    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)
    return pool


async def test_widget_query_public(async_client: AsyncClient):
    """POST /api/widget/query → works without Authorization header.

    Quota gates are patched out so we don't have to thread the new
    subscriptions / users mocks into the explicit fetchrow side_effect chain
    — those are exercised separately in test_billing.py / test_widget_public.py.
    """
    pool = _build_widget_pool()

    with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.widget_public.get_embeddings_batch",
               AsyncMock(return_value=[FAKE_EMBEDDING])), \
         patch("server.usage.is_quota_exhausted", AsyncMock(return_value=False)), \
         patch("server.usage.check_query_limit", AsyncMock(return_value=None)), \
         patch("server.usage.increment_query_usage", AsyncMock(return_value=None)), \
         patch("server.routes.widget_public.async_openai") as mock_ai:

        msg = MagicMock(); msg.content = "Widget answer here."
        choice = MagicMock(); choice.message = msg
        resp = MagicMock(); resp.choices = [choice]
        mock_ai.chat.completions.create = AsyncMock(return_value=resp)

        # No auth header — widget endpoint is public
        response = await async_client.post(
            "/api/widget/query",
            json={"question": "What does BotGPT do?", "project_id": str(TEST_PROJECT_ID)},
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert "answer" in body


async def test_widget_query_question_too_long(async_client: AsyncClient):
    """Questions > 1000 chars → 422 (Pydantic max_length)."""
    long_q = "x" * 1001
    response = await async_client.post(
        "/api/widget/query",
        json={"question": long_q, "project_id": str(TEST_PROJECT_ID)},
    )
    assert response.status_code == 422


async def test_widget_query_html_stripped(async_client: AsyncClient):
    """HTML tags in the question are stripped before processing."""
    pool = _build_widget_pool()

    received_questions: list[str] = []

    async def capture_embed(texts):
        received_questions.extend(texts)
        return [FAKE_EMBEDDING]

    with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.widget_public.get_embeddings_batch", side_effect=capture_embed), \
         patch("server.usage.is_quota_exhausted", AsyncMock(return_value=False)), \
         patch("server.usage.check_query_limit", AsyncMock(return_value=None)), \
         patch("server.usage.increment_query_usage", AsyncMock(return_value=None)), \
         patch("server.routes.widget_public.async_openai") as mock_ai:

        msg = MagicMock(); msg.content = "Stripped answer."
        choice = MagicMock(); choice.message = msg
        resp_obj = MagicMock(); resp_obj.choices = [choice]
        mock_ai.chat.completions.create = AsyncMock(return_value=resp_obj)

        await async_client.post(
            "/api/widget/query",
            json={"question": "<script>alert(1)</script>What is this?",
                  "project_id": str(TEST_PROJECT_ID)},
        )

    # The embedding call should receive the sanitised question (no tags)
    if received_questions:
        assert "<script>" not in received_questions[0]
        assert "What is this?" in received_questions[0]


async def test_widget_query_rate_limit(async_client: AsyncClient):
    """
    Sending > 10 requests rapidly from the same IP should eventually yield 429.
    We reset the in-memory sliding window before the test to get a clean state.
    """
    from server.middleware.rate_limit import _ip_limiter

    # Clear any existing counts so this test starts from 0
    _ip_limiter._mem_windows.clear()

    pool = _build_widget_pool()

    status_codes = []
    with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
         patch("server.routes.widget_public.get_embeddings_batch",
               AsyncMock(return_value=[FAKE_EMBEDDING])), \
         patch("server.usage.is_quota_exhausted", AsyncMock(return_value=False)), \
         patch("server.usage.check_query_limit", AsyncMock(return_value=None)), \
         patch("server.usage.increment_query_usage", AsyncMock(return_value=None)), \
         patch("server.routes.widget_public.get_rate_limit_for_user",
               AsyncMock(return_value=5)), \
         patch("server.routes.widget_public.async_openai") as mock_ai:

        msg = MagicMock(); msg.content = "ok"
        choice = MagicMock(); choice.message = msg
        resp_obj = MagicMock(); resp_obj.choices = [choice]
        mock_ai.chat.completions.create = AsyncMock(return_value=resp_obj)

        for _ in range(15):
            # Rebuild pool each iteration (side_effect exhausted after first pass)
            with patch("server.routes.widget_public.get_pool",
                       AsyncMock(return_value=_build_widget_pool())):
                r = await async_client.post(
                    "/api/widget/query",
                    json={"question": "ping", "project_id": str(TEST_PROJECT_ID)},
                )
                status_codes.append(r.status_code)

    assert 429 in status_codes, f"Expected 429 in {status_codes}"

    # Cleanup
    _ip_limiter._mem_windows.clear()
