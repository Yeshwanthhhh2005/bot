"""
Shared pytest fixtures for BotGPT server tests.

Provides:
  - async_client:   httpx.AsyncClient backed by the FastAPI app
  - fake_token:     helper that produces a signed HS256 JWT for test user
  - auth_headers:   Authorization header dict for authenticated requests
  - mock_pool:      asyncpg pool mock that returns controllable fake rows
  - mock_openai:    patches AsyncOpenAI so no real API calls are made
"""
from __future__ import annotations

import os
import uuid
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# Make sure OPENAI_API_KEY and DATABASE_URL are set to dummy values so
# config validation and module-level AsyncOpenAI() don't crash during import.
os.environ.setdefault("OPENAI_API_KEY", "sk-test-dummy")
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/testdb")
os.environ.setdefault("SUPABASE_JWT_SECRET", "test-jwt-secret-that-is-long-enough")

from server.main import app  # noqa: E402  (must come after env setup)

# ── Fake test user ────────────────────────────────────────────────────────────
TEST_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000042")
TEST_EMAIL = "test@example.com"
TEST_PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")


def make_fake_token() -> str:
    """Create a signed HS256 JWT accepted by verify_token() in test mode."""
    from jose import jwt as jose_jwt

    secret = os.environ["SUPABASE_JWT_SECRET"]
    payload = {
        "sub": str(TEST_USER_ID),
        "email": TEST_EMAIL,
        "exp": 9999999999,  # far future
    }
    return jose_jwt.encode(payload, secret, algorithm="HS256")


@pytest.fixture
def fake_token() -> str:
    return make_fake_token()


@pytest.fixture
def auth_headers(fake_token: str) -> dict:
    return {"Authorization": f"Bearer {fake_token}"}


# ── FastAPI async test client ─────────────────────────────────────────────────
@pytest_asyncio.fixture
async def async_client() -> AsyncGenerator[AsyncClient, None]:
    """httpx AsyncClient that talks directly to the FastAPI app (no real HTTP)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


# ── Mock asyncpg pool ─────────────────────────────────────────────────────────
def _make_mock_conn(rows=None, fetchrow_result=None, execute_result="UPDATE 1"):
    """Build a minimal asyncpg connection mock."""
    conn = MagicMock()
    conn.fetch = AsyncMock(return_value=rows or [])
    conn.fetchrow = AsyncMock(return_value=fetchrow_result)
    conn.execute = AsyncMock(return_value=execute_result)
    # Support async context manager: `async with pool.acquire() as conn`
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return conn, ctx


def make_mock_pool(rows=None, fetchrow_result=None, execute_result="UPDATE 1"):
    """Return a mock pool whose acquire() yields a controllable connection."""
    conn, ctx = _make_mock_conn(rows, fetchrow_result, execute_result)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)
    pool._conn = conn  # expose for assertions
    return pool


@pytest.fixture
def mock_pool():
    return make_mock_pool()


# ── Mock OpenAI (no real API calls) ──────────────────────────────────────────
def _fake_embedding(dim: int = 1536) -> list[float]:
    """Deterministic non-zero embedding vector for tests."""
    import math
    return [math.sin(i * 0.01) for i in range(dim)]


@pytest.fixture
def mock_openai():
    """
    Patch AsyncOpenAI so:
      - embeddings.create() returns one fake 1536-dim vector per input text
      - chat.completions.create() returns "Test answer"
      - models.list() returns a short model list
    """
    fake_vec = _fake_embedding()

    # Build embedding response mock
    emb_item = MagicMock()
    emb_item.embedding = fake_vec
    emb_resp = MagicMock()
    emb_resp.data = [emb_item]

    # Build chat response mock
    msg = MagicMock()
    msg.content = "Test answer"
    choice = MagicMock()
    choice.message = msg
    chat_resp = MagicMock()
    chat_resp.choices = [choice]

    # Build models list mock
    model_item = MagicMock()
    model_item.id = "gpt-4o-mini"
    models_resp = MagicMock()
    models_resp.data = [model_item]

    mock_client = MagicMock()
    mock_client.embeddings.create = AsyncMock(return_value=emb_resp)
    mock_client.chat.completions.create = AsyncMock(return_value=chat_resp)
    mock_client.models.list = AsyncMock(return_value=models_resp)

    with patch("openai.AsyncOpenAI", return_value=mock_client):
        with patch("server.embedding._get_embeddings_openai_async",
                   AsyncMock(return_value=[fake_vec])):
            with patch("server.routes.query.async_openai", mock_client):
                with patch("server.routes.widget_public.async_openai", mock_client):
                    yield mock_client
