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

# Tests of billing / quota gates assume MOCK_BILLING is OFF so the gate
# actually fires. Override any inherited value from the dev .env.
os.environ["MOCK_BILLING"] = "false"

from server.main import app  # noqa: E402  (must come after env setup)

# server/config.py calls load_dotenv(override=True) at import which CLOBBERS
# the env var above with the dev .env's MOCK_BILLING=true. The
# module-level _MOCK_BILLING in server.usage / server.auth already captured
# that True value. Force it off so quota gate tests can fire.
import server.usage as _usage  # noqa: E402
_usage._MOCK_BILLING = False

# Re-clear the env var AFTER .env was loaded by server.config. Code that
# reads os.getenv("MOCK_BILLING") at request time (e.g. the widget config
# endpoint's themes/handoff gate) would otherwise see "true" and skip plan
# checks — which makes plan-gate tests pass when they shouldn't.
os.environ["MOCK_BILLING"] = "false"
try:
    import server.auth as _auth  # noqa: E402
    if hasattr(_auth, "_MOCK_BILLING"):
        _auth._MOCK_BILLING = False
except Exception:
    pass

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
def _smart_fetchrow_default(sql: str, *args):
    """
    When a test doesn't override fetchrow_result, return a row shape that
    keeps the standard auth/permission checks happy.

    Why this exists: ``check_project_permission`` in server/permissions.py
    reads ``project_row["user_id"]`` to validate ownership. Many tests use
    the default mock and would otherwise hit ``KeyError: 'user_id'`` (a
    pre-existing 30+-test failure pattern). We return a row that says
    "this project is owned by the TEST_USER_ID" so permission passes.

    Tests that explicitly want a different fetchrow_result still override.
    """
    sql_low = (sql or "").lower()
    if "from projects" in sql_low:
        # Project row — return enough columns to satisfy every reader.
        return {
            "id": TEST_PROJECT_ID,
            "user_id": TEST_USER_ID,
            "name": "Test Project",
            "role": "owner",
            "bot_type": "rag",
            "allowed_origins": [],
            "widget_config": "{}",
            "chatbot_config": "{}",
            "identity_secret": "",
            "agentic_model": "gpt-4o-mini",
            "strict_rules": True,
            "per_customer_hourly_limit": 30,
            "pii_mode": "off",
            "moderation_level": "off",
            "retention_days": None,
            "monthly_usd_budget": 0,
        }
    if "from team_members" in sql_low:
        return None  # not a team-member by default
    if "from users" in sql_low:
        # `is_admin` was added during the admin-bypass work; readers default
        # to False if missing but explicit indexed access (`row["is_admin"]`)
        # raises KeyError on the dict-backed mocks below — include it here.
        return {"id": TEST_USER_ID, "email": TEST_EMAIL, "is_admin": False}
    if "from api_keys" in sql_low:
        # api_key auth path reads id, user_id, project_id, email
        return {
            "id": TEST_PROJECT_ID,  # any UUID
            "user_id": TEST_USER_ID,
            "project_id": None,
            "email": TEST_EMAIL,
        }
    if "from subscriptions" in sql_low:
        # Phase Query-Packs added remaining_queries / total_queries_purchased /
        # total_queries_used. is_quota_exhausted + check_query_limit read these
        # directly; missing them produces KeyError under the dict-row mock.
        # Default to a healthy balance so quota checks pass by default — tests
        # that want to exercise the gate explicitly override via fetchrow_result.
        return {
            "remaining_queries": 1_000_000,
            "total_queries_purchased": 1_000_000,
            "total_queries_used": 0,
            "plan_id": "pro",
            "plan_name": "Pro",
            "status": "active",
            "stripe_customer_id": None,
            "user_id": TEST_USER_ID,
            "queries_included": 1_000_000,
            "current_period_end": None,
            "stripe_subscription_id": None,
        }
    if "from plans" in sql_low:
        # Fall back to a Pro plan when a route looks up the user's plan.
        return {
            "id": "pro", "name": "Pro",
            "query_limit": 999_999, "document_limit": 999, "project_limit": 99,
            "max_file_size_mb": 50, "max_api_keys": 10, "max_scrape_pages": 1000,
            "rate_limit_per_min": 9999, "allow_streaming": True,
            "allow_handoff": True, "allow_export": True,
            "allow_remove_branding": True, "allow_custom_css": True,
            "allow_url_scraping": True, "allow_agentic": True,
            "max_agentic_tools_per_project": 50,
            "max_agentic_calls_per_month": 50000,
            "analytics_level": "advanced", "themes_available": "all",
            "support_level": "priority", "price_usd_cents": 9900,
            "price_inr_paise": 0,
            # Phase Query-Packs columns — readers do `int(r["queries_included"])`
            # / `r["is_one_time"]` which would KeyError without these.
            "queries_included": 1_000_000,
            "is_one_time": True,
            "sort_order": 99,
            "stripe_price_id_usd": None,
            "stripe_price_id_inr": None,
        }
    return None


def _make_mock_conn(rows=None, fetchrow_result=None, execute_result="UPDATE 1"):
    """Build a minimal asyncpg connection mock."""
    conn = MagicMock()
    conn.fetch = AsyncMock(return_value=rows or [])

    if fetchrow_result is None:
        # Smart default — SQL-aware fake row that satisfies common checks.
        async def _smart_fetchrow(sql, *args, **kwargs):
            return _smart_fetchrow_default(sql, *args)
        conn.fetchrow = AsyncMock(side_effect=_smart_fetchrow)
    else:
        conn.fetchrow = AsyncMock(return_value=fetchrow_result)
    conn.fetchval = AsyncMock(return_value=None)
    conn.execute = AsyncMock(return_value=execute_result)
    # asyncpg transactions: `async with conn.transaction():`
    _tx = MagicMock()
    _tx.__aenter__ = AsyncMock(return_value=None)
    _tx.__aexit__ = AsyncMock(return_value=False)
    conn.transaction = MagicMock(return_value=_tx)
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


# ── Default plan for quota tests (autouse, low priority) ─────────────────────
_DEFAULT_TEST_PLAN: dict = {
    "id": "pro", "name": "Pro",
    "query_limit": 999_999, "document_limit": 999, "project_limit": 99,
    "max_file_size_mb": 50, "max_api_keys": 10, "max_scrape_pages": 1000,
    "rate_limit_per_min": 9999, "allow_streaming": True,
    "allow_handoff": True, "allow_export": True,
    "allow_remove_branding": True, "allow_custom_css": True,
    "allow_url_scraping": True, "allow_agentic": True,
    "max_agentic_tools_per_project": 50,
    "max_agentic_calls_per_month": 50000,
    "analytics_level": "advanced", "themes_available": "all",
    "support_level": "priority", "price_usd_cents": 9900,
    "price_inr_paise": 0,
    "queries_included": 1_000_000,
    "is_one_time": True,
}


@pytest.fixture(autouse=True)
def _default_plan_lookup(request):
    """
    Patch get_plan_for_user across server.usage so route tests that don't
    explicitly mock plan lookup get a generous Pro plan and quota gates
    don't fire on incidental dict-shape mismatches.

    Tests that want to test the gate itself (e.g. test_billing.py) opt out
    via the ``no_default_plan`` marker.
    """
    if request.node.get_closest_marker("no_default_plan"):
        yield
        return

    from unittest.mock import patch, AsyncMock
    plan_mock = AsyncMock(return_value=_DEFAULT_TEST_PLAN)
    with patch("server.usage.get_plan_for_user", plan_mock), \
         patch("server.usage.get_rag_profile_for_project",
               AsyncMock(return_value={"top_k": 50, "max_context_chars": 100000,
                                       "max_tokens": {"short": 500, "medium": 1500, "detailed": 4096}})):
        yield


# ── LLM client cache reset (test isolation) ──────────────────────────────────
@pytest.fixture(autouse=True)
def _reset_llm_client_cache():
    """
    server.llm_client caches OpenAI/Anthropic client instances per-API-key so
    we don't pay httpx pool setup on every turn. In tests, the cache holds
    stale clients across tests and patches to ``openai.AsyncOpenAI`` only
    affect newly-constructed clients. Clearing the cache before each test
    forces every test to construct a fresh (mockable) client.
    """
    try:
        from server import llm_client as _lc
        _lc._openai_clients.clear()
        _lc._anthropic_clients.clear()
    except Exception:
        pass
    yield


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
