"""
E2E tests: full API journeys using httpx.AsyncClient against the FastAPI app.
Tests cover four user paths: project/document workflow, billing,
account management, and the public widget endpoint.

All tests mock asyncpg pool and external services (OpenAI, storage) so no
real database, network, or disk I/O is required.
"""
from __future__ import annotations

import io
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from server.auth import TokenData, get_current_user
from server.main import app

# ── Shared test constants ─────────────────────────────────────────────────────

TEST_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000042")
TEST_PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
TEST_DOC_ID = uuid.UUID("00000000-0000-0000-0000-000000000099")
WIDGET_PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000055")

FREE_PLAN = {
    "id": "free", "name": "Free",
    "query_limit": 100, "document_limit": 10, "project_limit": 10,
    "max_file_size_mb": 50, "max_api_keys": 0, "max_scrape_pages": 0,
    "rate_limit_per_min": 5,
    "allow_streaming": False, "allow_handoff": False, "allow_export": False,
    "allow_remove_branding": False, "allow_custom_css": False, "allow_url_scraping": False,
    "analytics_level": "basic", "themes_available": "limited",
    "support_level": "none", "price_usd_cents": 0, "price_inr_paise": 0,
}

FAKE_TOKEN_DATA = TokenData(user_id=TEST_USER_ID, email="e2e@example.com")


# ── Auth override (applied to all tests in this module) ───────────────────────

def _auth_override() -> TokenData:
    return FAKE_TOKEN_DATA


@pytest.fixture(autouse=True)
def override_auth():
    """Replace JWT verification with a stub for all tests in this module."""
    app.dependency_overrides[get_current_user] = _auth_override
    yield
    app.dependency_overrides.pop(get_current_user, None)


# ── Mock pool helpers ─────────────────────────────────────────────────────────

def _make_conn(
    fetchrow_side_effect=None,
    fetch_return=None,
    execute_return: str = "DELETE 0",
):
    """Build a minimal asyncpg connection mock."""
    conn = MagicMock()
    if fetchrow_side_effect is not None:
        conn.fetchrow = AsyncMock(side_effect=fetchrow_side_effect)
    else:
        conn.fetchrow = AsyncMock(return_value=None)
    conn.fetch = AsyncMock(return_value=fetch_return if fetch_return is not None else [])
    conn.execute = AsyncMock(return_value=execute_return)
    # asyncpg transaction: `async with conn.transaction():`
    txn = MagicMock()
    txn.__aenter__ = AsyncMock(return_value=None)
    txn.__aexit__ = AsyncMock(return_value=False)
    conn.transaction = MagicMock(return_value=txn)
    # Pool acquire context manager
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return conn, ctx


def _make_pool(
    fetchrow_side_effect=None,
    fetch_return=None,
    execute_return: str = "DELETE 0",
):
    """Return a mock pool whose acquire() yields a configurable connection."""
    conn, ctx = _make_conn(fetchrow_side_effect, fetch_return, execute_return)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)
    pool._conn = conn
    return pool


# ── TestFullUserJourney ───────────────────────────────────────────────────────

class TestFullUserJourney:
    """Core workflow: list projects → create project → upload document."""

    async def test_list_projects_returns_empty_list(self, async_client: AsyncClient):
        """GET /api/projects returns [] when the user has no projects."""
        pool = _make_pool(fetch_return=[])
        with patch("server.routes.projects.get_pool", AsyncMock(return_value=pool)):
            resp = await async_client.get(
                "/api/projects",
                headers={"Authorization": "Bearer fake"},
            )

        assert resp.status_code == 200
        assert resp.json() == []

    async def test_list_projects_returns_owned_projects(self, async_client: AsyncClient):
        """GET /api/projects returns projects belonging to the user."""
        # ``list_projects`` selects bot_type, agentic_model, per_customer_hourly_limit,
        # strict_rules in addition to id/name — every column the SELECT reads must
        # be present in the mock row or the ProjectOut list-comp raises KeyError.
        project_rows = [
            {
                "id": TEST_PROJECT_ID, "name": "Customer Support Bot",
                "bot_type": "rag_faq", "agentic_model": "gpt-4o",
                "per_customer_hourly_limit": 30, "strict_rules": True,
            },
        ]
        pool = _make_pool(fetch_return=project_rows)
        with patch("server.routes.projects.get_pool", AsyncMock(return_value=pool)):
            resp = await async_client.get(
                "/api/projects",
                headers={"Authorization": "Bearer fake"},
            )

        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["name"] == "Customer Support Bot"

    async def test_create_project(self, async_client: AsyncClient):
        """POST /api/projects creates a project and returns it."""
        count_row = {"n": 0}                                         # project count for limit check
        insert_row = {
            "id": TEST_PROJECT_ID, "name": "My Bot",
            "bot_type": "rag_faq", "agentic_model": "gpt-4o",
        }                                                            # INSERT RETURNING
        pool = _make_pool(fetchrow_side_effect=[count_row, insert_row])

        with patch("server.routes.projects.get_pool", AsyncMock(return_value=pool)), \
             patch("server.usage.get_plan_for_user", AsyncMock(return_value=FREE_PLAN)):
            resp = await async_client.post(
                "/api/projects",
                json={"name": "My Bot"},
                headers={"Authorization": "Bearer fake"},
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "My Bot"
        assert "id" in data

    async def test_upload_document(self, async_client: AsyncClient):
        """POST /api/documents/upload returns 200 with status 'processing'."""
        now = datetime.now(timezone.utc)
        perm_row = {"user_id": TEST_USER_ID}                         # check_project_permission
        count_row = {"n": 0}                                         # check_document_limit count
        insert_row = {"id": TEST_DOC_ID, "created_at": now}          # INSERT RETURNING

        pool = _make_pool(fetchrow_side_effect=[perm_row, count_row, insert_row])
        mock_storage = MagicMock()
        mock_storage.save = AsyncMock()

        with patch("server.routes.documents.get_pool", AsyncMock(return_value=pool)), \
             patch("server.routes.documents.get_storage", return_value=mock_storage), \
             patch("server.routes.documents._process_document_task", AsyncMock()), \
             patch("server.usage.get_plan_for_user", AsyncMock(return_value=FREE_PLAN)):
            files = {"files": ("notes.txt", io.BytesIO(b"Hello world"), "text/plain")}
            resp = await async_client.post(
                f"/api/documents/upload?project_id={TEST_PROJECT_ID}",
                files=files,
                headers={"Authorization": "Bearer fake"},
            )

        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["status"] == "processing"
        assert data[0]["name"] == "notes.txt"

    async def test_upload_disallows_invalid_extension(self, async_client: AsyncClient):
        """POST /api/documents/upload rejects disallowed file extensions.

        The route now runs check_project_permission first, which reads
        ``projects.user_id``. The mock must satisfy that ownership check or
        the route returns 404 before the extension validator ever fires.
        """
        perm_row = {"user_id": TEST_USER_ID}       # ownership ok
        count_row = {"n": 0}                       # document_limit check passes
        pool = _make_pool(fetchrow_side_effect=[perm_row, count_row])
        with patch("server.routes.documents.get_pool", AsyncMock(return_value=pool)), \
             patch("server.usage.get_plan_for_user", AsyncMock(return_value=FREE_PLAN)):
            files = {"files": ("script.exe", io.BytesIO(b"MZ"), "application/octet-stream")}
            resp = await async_client.post(
                f"/api/documents/upload?project_id={TEST_PROJECT_ID}",
                files=files,
                headers={"Authorization": "Bearer fake"},
            )

        assert resp.status_code == 400
        assert "not allowed" in resp.json().get("detail", "").lower()


# ── TestBillingJourney ────────────────────────────────────────────────────────

class TestBillingJourney:
    """Billing: public plans listing and authenticated usage summary."""

    async def test_list_plans_global(self, async_client: AsyncClient):
        """GET /api/billing/plans returns plans in USD for global region.

        Pricing now uses the new ``country`` param (still accepts legacy
        ``region`` via the back-compat shim). The endpoint also requires
        ``queries_included`` / ``is_one_time`` / ``allow_agentic`` columns
        added by the Phase Query-Packs migration (016).
        """
        plan_row = {
            "id": "free", "name": "Free",
            "query_limit": 100, "queries_included": 15, "is_one_time": True,
            "document_limit": 3, "project_limit": 1,
            "max_file_size_mb": 5, "max_api_keys": 0, "max_scrape_pages": 0,
            "rate_limit_per_min": 5,
            "allow_streaming": False, "allow_handoff": False, "allow_export": False,
            "allow_remove_branding": False, "allow_custom_css": False,
            "allow_url_scraping": False, "allow_agentic": False,
            "analytics_level": "basic",
            "themes_available": "limited", "support_level": "none",
            "price_usd_cents": 0, "price_inr_paise": 0, "sort_order": 0,
        }
        pool = _make_pool(fetch_return=[plan_row])
        with patch("server.routes.billing.get_pool", AsyncMock(return_value=pool)):
            resp = await async_client.get("/api/billing/plans?country=US")

        assert resp.status_code == 200
        data = resp.json()
        assert data["currency"] == "usd"
        assert data["currency_symbol"] == "$"
        assert data["gateway"] == "stripe"
        assert len(data["plans"]) == 1
        assert data["plans"][0]["id"] == "free"
        assert data["plans"][0]["price"] == 0.0

    async def test_list_plans_india(self, async_client: AsyncClient):
        """GET /api/billing/plans?country=IN returns prices in INR (₹).

        India uses the explicit ``price_inr_paise`` column (native currency)
        rather than USD-converted pricing.
        """
        plan_row = {
            "id": "starter", "name": "Starter",
            "query_limit": 500, "queries_included": 700, "is_one_time": True,
            "document_limit": 10, "project_limit": 3,
            "max_file_size_mb": 10, "max_api_keys": 2, "max_scrape_pages": 5,
            "rate_limit_per_min": 20,
            "allow_streaming": True, "allow_handoff": False, "allow_export": False,
            "allow_remove_branding": False, "allow_custom_css": False,
            "allow_url_scraping": False, "allow_agentic": False,
            "analytics_level": "basic",
            "themes_available": "limited", "support_level": "email",
            "price_usd_cents": 500, "price_inr_paise": 41500, "sort_order": 1,
        }
        pool = _make_pool(fetch_return=[plan_row])
        with patch("server.routes.billing.get_pool", AsyncMock(return_value=pool)):
            resp = await async_client.get("/api/billing/plans?country=IN")

        assert resp.status_code == 200
        data = resp.json()
        assert data["currency"] == "inr"
        assert data["plans"][0]["price_display"].startswith("₹")
        # Gateway routing: India → PhonePe when configured, else Stripe-INR.
        assert data["gateway"] in ("phonepe", "stripe")

    async def test_get_usage(self, async_client: AsyncClient):
        """GET /api/billing/usage returns the query-pack balance + plan features.

        After Phase Query-Packs, the response shape changed:
          * ``queries`` block reports {remaining, purchased, used, current_bundle}
          * old ``usage.documents`` block was removed (documents aren't billed)
          * ``status`` still comes off the subscriptions row
        """
        sub_row = {
            "plan_name": "Free", "plan_id": "free", "status": "active",
            "stripe_customer_id": None, "stripe_subscription_id": None,
            "user_id": TEST_USER_ID, "current_period_end": None,
            "queries_included": 15,
            # Query-pack balance columns:
            "remaining_queries": 10, "total_queries_purchased": 0,
            "total_queries_used": 5,
        }
        # _get_or_create_subscription (1 fetchrow) then get_query_balance (1 fetchrow).
        balance_row = {
            "remaining_queries": 10, "total_queries_purchased": 0,
            "total_queries_used": 5,
        }
        pool = _make_pool(fetchrow_side_effect=[sub_row, balance_row])
        # ``server.routes.billing`` does ``from server.usage import get_plan_for_user``
        # so the route has its own binding — patching ``server.usage.*`` does NOT
        # redirect it. Patch the route's namespace directly.
        with patch("server.routes.billing.get_pool", AsyncMock(return_value=pool)), \
             patch("server.routes.billing.get_plan_for_user", AsyncMock(return_value=FREE_PLAN)), \
             patch("server.routes.billing.get_query_balance", AsyncMock(return_value={
                 "remaining": 10, "purchased": 0, "used": 5,
             })):
            resp = await async_client.get(
                "/api/billing/usage",
                headers={"Authorization": "Bearer fake"},
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["plan"] == "free"
        assert data["status"] == "active"
        assert data["queries"]["remaining"] == 10
        assert data["queries"]["used"] == 5
        # Back-compat block still present and consistent with the new fields.
        assert data["usage"]["queries"]["used"] == 5
        assert data["usage"]["queries"]["remaining"] == 10


# ── TestAccountJourney ────────────────────────────────────────────────────────

class TestAccountJourney:
    """GDPR: data export and account deletion."""

    async def test_export_data_empty_account(self, async_client: AsyncClient):
        """GET /api/account/export returns JSON download with empty lists for a fresh user."""
        # conn.fetch always returns [] — projects list is empty, all nested queries skipped.
        pool = _make_pool(fetch_return=[])
        with patch("server.routes.account.get_pool", AsyncMock(return_value=pool)):
            resp = await async_client.get(
                "/api/account/export",
                headers={"Authorization": "Bearer fake"},
            )

        assert resp.status_code == 200
        assert "attachment" in resp.headers.get("content-disposition", "")
        data = resp.json()
        assert data["user_id"] == str(TEST_USER_ID)
        assert data["projects"] == []
        assert "subscriptions" in data

    async def test_export_data_includes_projects(self, async_client: AsyncClient):
        """GET /api/account/export includes project data when projects exist."""
        project_row = {
            "id": TEST_PROJECT_ID, "name": "Test Project",
            "user_id": TEST_USER_ID, "created_at": datetime.now(timezone.utc),
        }
        # First fetch call returns projects; subsequent calls return []
        fetch_calls = [
            [project_row],  # SELECT * FROM projects
            [],             # SELECT * FROM documents
            [],             # SELECT * FROM queries
            [],             # SELECT * FROM chat_sessions
            [],             # SELECT * FROM webhook_actions
            [],             # SELECT * FROM custom_actions
            [],             # SELECT * FROM contacts
            [],             # SELECT * FROM leads
            [],             # SELECT * FROM subscriptions
            [],             # SELECT * FROM usage_tracking
            [],             # SELECT id, name... FROM api_keys
            [],             # SELECT * FROM team_members
            [],             # SELECT * FROM audit_log
        ]
        conn, ctx = _make_conn()
        conn.fetch = AsyncMock(side_effect=fetch_calls)
        pool = MagicMock()
        pool.acquire = MagicMock(return_value=ctx)

        with patch("server.routes.account.get_pool", AsyncMock(return_value=pool)):
            resp = await async_client.get(
                "/api/account/export",
                headers={"Authorization": "Bearer fake"},
            )

        assert resp.status_code == 200
        data = resp.json()
        assert len(data["projects"]) == 1
        assert data["projects"][0]["name"] == "Test Project"

    async def test_delete_account_no_projects(self, async_client: AsyncClient):
        """DELETE /api/account deletes the user and returns a confirmation message."""
        pool = _make_pool(fetch_return=[])  # SELECT id FROM projects → []

        with patch("server.routes.account.get_pool", AsyncMock(return_value=pool)):
            resp = await async_client.delete(
                "/api/account",
                headers={"Authorization": "Bearer fake"},
            )

        assert resp.status_code == 200
        detail = resp.json().get("detail", "")
        assert "deleted" in detail.lower()


# ── TestWidgetPublicJourney ───────────────────────────────────────────────────

class TestWidgetPublicJourney:
    """Public widget endpoints: config lookup."""

    async def test_get_widget_config_found(self, async_client: AsyncClient):
        """GET /api/widget/config returns widget appearance for a valid project."""
        # Mock row must include the handoff_* columns added by migration 015 —
        # the endpoint reads them to compute the handoff_available flag.
        project_row = {
            "widget_config": '{"bot_name": "Aria", "theme_color": "#ff0000", "welcome_message": "Hi!"}',
            "chatbot_config": '{"language": "en"}',
            "handoff_enabled": False,
            "handoff_triggers": [],
        }
        owner_row = {"user_id": TEST_USER_ID}
        pool = _make_pool(fetchrow_side_effect=[project_row, owner_row])

        with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
             patch("server.usage.get_plan_for_user", AsyncMock(return_value=FREE_PLAN)):
            resp = await async_client.get(
                f"/api/widget/config?project_id={WIDGET_PROJECT_ID}"
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["bot_name"] == "Aria"
        assert data["theme_color"] == "#ff0000"
        assert data["welcome_message"] == "Hi!"

    async def test_get_widget_config_not_found(self, async_client: AsyncClient):
        """GET /api/widget/config returns 404 for an unknown project."""
        pool = _make_pool(fetchrow_side_effect=[None])  # fetchrow returns None → project not found

        unknown_id = uuid.UUID("ffffffff-ffff-ffff-ffff-ffffffffffff")
        with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)):
            resp = await async_client.get(f"/api/widget/config?project_id={unknown_id}")

        assert resp.status_code == 404

    async def test_get_widget_config_defaults(self, async_client: AsyncClient):
        """GET /api/widget/config fills in default values when widget_config is empty."""
        project_row = {
            "widget_config": None,
            "chatbot_config": None,
            "handoff_enabled": False,
            "handoff_triggers": [],
        }
        owner_row = {"user_id": TEST_USER_ID}
        another_project_id = uuid.UUID("00000000-0000-0000-0000-000000000066")
        pool = _make_pool(fetchrow_side_effect=[project_row, owner_row])

        with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
             patch("server.usage.get_plan_for_user", AsyncMock(return_value=FREE_PLAN)):
            resp = await async_client.get(
                f"/api/widget/config?project_id={another_project_id}"
            )

        assert resp.status_code == 200
        data = resp.json()
        # Should use defaults
        assert data["bot_name"] == "Assistant"
        assert data["theme_color"] == "#6366f1"
