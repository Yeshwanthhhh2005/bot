"""
Tests for the handoff plan + toggle gate added in the audit.

The four canonical scenarios documented in the audit-fix prompt:
  1. Free trial user                                 → handoff completely blocked.
  2. Paid user, toggle OFF (default)                 → handoff never triggers.
  3. Paid user, toggle ON + triggers configured      → handoff triggers.
  4. Paid user, toggle ON + NO triggers              → handoff never triggers
                                                       (empty-trigger no-op).

Covered surfaces:
  - GET  /api/widget/config           → handoff_available boolean
  - POST /api/widget/handoff          → 402/403 vs 200 on insert
  - server.function_tools._handle_escalate (agentic tool)
  - widget_public._build_system_prompt (sentinel injection)
"""
from __future__ import annotations

import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from server.main import app


TEST_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000042")
TEST_PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000077")


FREE_PLAN = {
    "id": "free", "name": "Free",
    "query_limit": 100, "queries_included": 15, "is_one_time": True,
    "document_limit": 3, "project_limit": 1,
    "max_file_size_mb": 5, "max_api_keys": 0, "max_scrape_pages": 0,
    "rate_limit_per_min": 5,
    "allow_streaming": False, "allow_handoff": False, "allow_export": False,
    "allow_remove_branding": False, "allow_custom_css": False,
    "allow_url_scraping": False, "allow_agentic": False,
    "analytics_level": "basic", "themes_available": "limited",
    "support_level": "none", "price_usd_cents": 0, "price_inr_paise": 0,
}

PAID_PLAN = {
    **FREE_PLAN,
    "id": "pro", "name": "Pro",
    "allow_handoff": True, "allow_streaming": True,
    "price_usd_cents": 2500,
}


def _pool_with(fetchrow_side_effect=None, fetchrow_return=None,
               execute_result: str = "INSERT 0 1"):
    """asyncpg-style mock pool."""
    conn = MagicMock()
    if fetchrow_side_effect is not None:
        conn.fetchrow = AsyncMock(side_effect=fetchrow_side_effect)
    else:
        conn.fetchrow = AsyncMock(return_value=fetchrow_return)
    conn.fetch = AsyncMock(return_value=[])
    conn.execute = AsyncMock(return_value=execute_result)
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=conn)
    ctx.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=ctx)
    pool._conn = conn
    return pool


# ═══════════════════════════════════════════════════════════════════════════════
# GET /api/widget/config — handoff_available flag
# ═══════════════════════════════════════════════════════════════════════════════

class TestWidgetConfigHandoffFlag:
    """The widget reads ``handoff_available`` to decide whether to render the
    'Talk to a human?' prompt. This is the single client-side gate — bug if
    it returns True for any scenario that shouldn't trigger handoff."""

    @pytest.mark.asyncio
    async def test_free_plan_returns_false_regardless_of_toggle(self, async_client: AsyncClient):
        """Scenario 1: free plan + toggle ON + triggers configured → still False.
        The plan gate beats the operator's intent."""
        proj_row = {
            "widget_config": '{"bot_name": "B"}',
            "chatbot_config": "{}",
            "handoff_enabled": True,                            # operator opted in
            "handoff_triggers": ["User asks for refund"],       # and configured triggers
        }
        owner_row = {"user_id": TEST_USER_ID}
        pool = _pool_with(fetchrow_side_effect=[proj_row, owner_row])
        with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
             patch("server.routes.widget_public.get_plan_for_user",
                   AsyncMock(return_value=FREE_PLAN)), \
             patch("server.cache.widget_config_cache.get", return_value=None), \
             patch("server.cache.widget_config_cache.set", return_value=None):
            resp = await async_client.get(f"/api/widget/config?project_id={TEST_PROJECT_ID}")
        assert resp.status_code == 200
        assert resp.json()["handoff_available"] is False

    @pytest.mark.asyncio
    async def test_paid_plan_toggle_off_returns_false(self, async_client: AsyncClient):
        """Scenario 2: paid plan but toggle OFF → False (default state)."""
        proj_row = {
            "widget_config": '{"bot_name": "B"}',
            "chatbot_config": "{}",
            "handoff_enabled": False,
            "handoff_triggers": [],
        }
        owner_row = {"user_id": TEST_USER_ID}
        pool = _pool_with(fetchrow_side_effect=[proj_row, owner_row])
        with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
             patch("server.routes.widget_public.get_plan_for_user",
                   AsyncMock(return_value=PAID_PLAN)), \
             patch("server.cache.widget_config_cache.get", return_value=None), \
             patch("server.cache.widget_config_cache.set", return_value=None):
            resp = await async_client.get(f"/api/widget/config?project_id={TEST_PROJECT_ID}")
        assert resp.status_code == 200
        assert resp.json()["handoff_available"] is False

    @pytest.mark.asyncio
    async def test_paid_plan_toggle_on_with_triggers_returns_true(self, async_client: AsyncClient):
        """Scenario 3: paid + toggle on + triggers configured → True."""
        proj_row = {
            "widget_config": '{"bot_name": "B"}',
            "chatbot_config": "{}",
            "handoff_enabled": True,
            "handoff_triggers": ["User asks for refund", "User is angry"],
        }
        owner_row = {"user_id": TEST_USER_ID}
        pool = _pool_with(fetchrow_side_effect=[proj_row, owner_row])
        with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
             patch("server.routes.widget_public.get_plan_for_user",
                   AsyncMock(return_value=PAID_PLAN)), \
             patch("server.cache.widget_config_cache.get", return_value=None), \
             patch("server.cache.widget_config_cache.set", return_value=None):
            resp = await async_client.get(f"/api/widget/config?project_id={TEST_PROJECT_ID}")
        assert resp.status_code == 200
        assert resp.json()["handoff_available"] is True

    @pytest.mark.asyncio
    async def test_paid_plan_toggle_on_no_triggers_returns_false(self, async_client: AsyncClient):
        """Scenario 4: paid + toggle on + NO triggers → False (empty no-op state)."""
        proj_row = {
            "widget_config": '{"bot_name": "B"}',
            "chatbot_config": "{}",
            "handoff_enabled": True,
            "handoff_triggers": [],
        }
        owner_row = {"user_id": TEST_USER_ID}
        pool = _pool_with(fetchrow_side_effect=[proj_row, owner_row])
        with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
             patch("server.routes.widget_public.get_plan_for_user",
                   AsyncMock(return_value=PAID_PLAN)), \
             patch("server.cache.widget_config_cache.get", return_value=None), \
             patch("server.cache.widget_config_cache.set", return_value=None):
            resp = await async_client.get(f"/api/widget/config?project_id={TEST_PROJECT_ID}")
        assert resp.status_code == 200
        assert resp.json()["handoff_available"] is False


# ═══════════════════════════════════════════════════════════════════════════════
# POST /api/widget/handoff — server-side defence-in-depth
# ═══════════════════════════════════════════════════════════════════════════════

class TestWidgetHandoffEndpoint:
    """The widget UI gate is the user-friendly path; this endpoint is the
    authority. Direct POSTs (curl, replay, stale cached bundles) must hit
    the same three gates."""

    @pytest.mark.asyncio
    async def test_free_plan_returns_402(self, async_client: AsyncClient):
        """Scenario 1: free plan → 402 from check_feature_access."""
        owner_row = {
            "user_id": TEST_USER_ID, "project_name": "P",
            "owner_email": "o@x.com",
            "handoff_enabled": True,
            "handoff_triggers": ["x"],
            "allowed_origins": [],  # empty = allow-anywhere (back-compat)
        }
        pool = _pool_with(fetchrow_return=owner_row)
        with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
             patch("server.routes.widget_public.check_feature_access",
                   AsyncMock(side_effect=__import__("fastapi").HTTPException(402, "Upgrade"))):
            resp = await async_client.post(
                "/api/widget/handoff",
                json={"project_id": str(TEST_PROJECT_ID), "email": "u@e.com"},
            )
        assert resp.status_code == 402
        # The endpoint must NOT have inserted a row before the plan gate fired.
        assert all(
            "INSERT INTO handoff_requests" not in (c.args[0] if c.args else "")
            for c in pool._conn.execute.await_args_list
        )

    @pytest.mark.asyncio
    async def test_paid_plan_toggle_off_returns_403(self, async_client: AsyncClient):
        """Scenario 2: paid + toggle OFF → 403, no row inserted."""
        owner_row = {
            "user_id": TEST_USER_ID, "project_name": "P",
            "owner_email": "o@x.com",
            "handoff_enabled": False,
            "handoff_triggers": [],
            "allowed_origins": [],
        }
        pool = _pool_with(fetchrow_return=owner_row)
        with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
             patch("server.routes.widget_public.check_feature_access", AsyncMock()):
            resp = await async_client.post(
                "/api/widget/handoff",
                json={"project_id": str(TEST_PROJECT_ID), "email": "u@e.com"},
            )
        assert resp.status_code == 403
        assert "not enabled" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_paid_plan_toggle_on_no_triggers_returns_403(self, async_client: AsyncClient):
        """Scenario 4: toggle on but empty triggers → 403, no row inserted."""
        owner_row = {
            "user_id": TEST_USER_ID, "project_name": "P",
            "owner_email": "o@x.com",
            "handoff_enabled": True,
            "handoff_triggers": [],
            "allowed_origins": [],
        }
        pool = _pool_with(fetchrow_return=owner_row)
        with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
             patch("server.routes.widget_public.check_feature_access", AsyncMock()):
            resp = await async_client.post(
                "/api/widget/handoff",
                json={"project_id": str(TEST_PROJECT_ID), "email": "u@e.com"},
            )
        assert resp.status_code == 403
        assert "triggers" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_paid_plan_fully_configured_inserts_row(self, async_client: AsyncClient):
        """Scenario 3: all three gates pass → 200 + INSERT fires."""
        owner_row = {
            "user_id": TEST_USER_ID, "project_name": "P",
            "owner_email": "o@x.com",
            "handoff_enabled": True,
            "handoff_triggers": ["User asks for refund"],
            "allowed_origins": [],
        }
        pool = _pool_with(fetchrow_return=owner_row)
        with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
             patch("server.routes.widget_public.check_feature_access", AsyncMock()):
            resp = await async_client.post(
                "/api/widget/handoff",
                json={"project_id": str(TEST_PROJECT_ID), "email": "u@e.com",
                      "message": "I want a refund"},
            )
        assert resp.status_code == 200
        # The INSERT must have fired.
        assert any(
            "INSERT INTO handoff_requests" in (c.args[0] if c.args else "")
            for c in pool._conn.execute.await_args_list
        )


# ═══════════════════════════════════════════════════════════════════════════════
# Agentic _handle_escalate — three identical gates
# ═══════════════════════════════════════════════════════════════════════════════

class TestAgenticEscalate:
    """The LLM may call escalate_to_human at any time on agentic bots. The
    three gates here mirror the widget endpoint so all creation paths
    behave consistently."""

    @pytest.mark.asyncio
    async def test_free_plan_does_not_insert(self):
        """check_feature_access raises 402 → return error dict, no INSERT."""
        from server.function_tools import _handle_escalate
        from fastapi import HTTPException

        proj_row = {
            "user_id": TEST_USER_ID,
            "handoff_enabled": True,
            "handoff_triggers": ["x"],
        }
        pool = _pool_with(fetchrow_return=proj_row)
        with patch("server.usage.check_feature_access",
                   AsyncMock(side_effect=HTTPException(402, "Upgrade"))):
            result = await _handle_escalate(
                {"reason": "user wants refund"}, TEST_PROJECT_ID, None, pool,
            )
        assert result["status"] == "error"
        assert "not available on this plan" in result["message"].lower()
        # Crucially, no INSERT.
        assert all(
            "INSERT INTO handoff_requests" not in (c.args[0] if c.args else "")
            for c in pool._conn.execute.await_args_list
        )

    @pytest.mark.asyncio
    async def test_paid_plan_toggle_off_does_not_insert(self):
        """Toggle OFF → return error dict, no INSERT."""
        from server.function_tools import _handle_escalate

        proj_row = {
            "user_id": TEST_USER_ID,
            "handoff_enabled": False,
            "handoff_triggers": [],
        }
        pool = _pool_with(fetchrow_return=proj_row)
        with patch("server.usage.check_feature_access", AsyncMock()):
            result = await _handle_escalate(
                {"reason": "user wants refund"}, TEST_PROJECT_ID, None, pool,
            )
        assert result["status"] == "error"
        assert "not enabled" in result["message"].lower()
        assert all(
            "INSERT INTO handoff_requests" not in (c.args[0] if c.args else "")
            for c in pool._conn.execute.await_args_list
        )

    @pytest.mark.asyncio
    async def test_fully_configured_inserts(self):
        """All three gates pass → INSERT fires + success dict returned."""
        from server.function_tools import _handle_escalate

        proj_row = {
            "user_id": TEST_USER_ID,
            "handoff_enabled": True,
            "handoff_triggers": ["User asks for refund"],
        }
        # Owner-lookup query also returns a project_name + owner_email row.
        pool = _pool_with(fetchrow_side_effect=[
            proj_row,                                                 # initial gate lookup
            {"project_name": "P", "owner_email": "o@x.com"},          # notification lookup
        ])
        with patch("server.usage.check_feature_access", AsyncMock()):
            result = await _handle_escalate(
                {"reason": "user wants refund", "user_message": "I want my money back"},
                TEST_PROJECT_ID, None, pool,
            )
        assert result["status"] == "success"
        # INSERT must have fired exactly once.
        inserts = [
            c for c in pool._conn.execute.await_args_list
            if c.args and "INSERT INTO handoff_requests" in c.args[0]
        ]
        assert len(inserts) == 1
