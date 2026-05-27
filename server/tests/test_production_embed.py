"""
Tests for the cross-origin production-embed surface added in the audit.

Three concerns covered:
  1. WidgetCORSMiddleware echoes Origin on /api/widget/* paths so the embed
     works on any third-party domain. Non-widget paths are unaffected by it.
  2. /api/embed/config returns API + widget URLs the dashboard bakes into
     the embed snippet. Falls back to request.base_url when no override is set.
  3. widget.v1.js carries the Cross-Origin-Resource-Policy: cross-origin
     header so Chrome's CORB doesn't block it when loaded from a CDN onto
     a third-party origin.
  4. POST /api/widget/handoff enforces the per-project allowed_origins
     allowlist (parity with widget_query and widget_query_stream).
"""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from server.main import app


TEST_PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000088")
TEST_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000042")


# ═══════════════════════════════════════════════════════════════════════════════
# WidgetCORSMiddleware
# ═══════════════════════════════════════════════════════════════════════════════

class TestWidgetCORSMiddleware:
    """The middleware echoes the requesting Origin on /api/widget/* paths so
    the embed works on any customer domain — security is enforced by the
    per-project allowed_origins check at the route level."""

    @pytest.mark.asyncio
    async def test_widget_path_options_preflight_returns_204_with_cors_headers(self, async_client: AsyncClient):
        """Preflight from a third-party origin returns 204 with echoed Origin."""
        resp = await async_client.options(
            "/api/widget/config",
            headers={
                "Origin": "https://shop.customer-example.com",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "Content-Type",
            },
        )
        assert resp.status_code == 204
        assert resp.headers["Access-Control-Allow-Origin"] == "https://shop.customer-example.com"
        assert resp.headers["Access-Control-Allow-Credentials"] == "true"
        assert "GET" in resp.headers["Access-Control-Allow-Methods"]
        assert "Origin" in resp.headers["Vary"]

    @pytest.mark.asyncio
    async def test_widget_path_get_echoes_origin(self, async_client: AsyncClient):
        """Real GET on a widget path returns the echoed Origin header."""
        # Stub the route dependencies so we can focus on CORS behaviour.
        with patch("server.routes.widget_public.get_pool",
                   AsyncMock(side_effect=RuntimeError("db disabled for test"))):
            resp = await async_client.get(
                f"/api/widget/config?project_id={TEST_PROJECT_ID}",
                headers={"Origin": "https://wordpress.example.com"},
            )
        # The endpoint may 503 because we stubbed the DB, but the CORS headers
        # are middleware-level and should be present regardless of the body.
        assert resp.headers.get("Access-Control-Allow-Origin") == "https://wordpress.example.com"
        # Vary may pick up "Accept-Encoding" from GZipMiddleware further down
        # the stack — assert membership, not equality.
        vary = resp.headers.get("Vary", "")
        assert "Origin" in vary, f"Vary header missing Origin: {vary!r}"

    @pytest.mark.asyncio
    async def test_dashboard_path_does_not_echo_unconfigured_origin(self, async_client: AsyncClient):
        """A non-widget path must NOT be CORS-relaxed by the widget middleware.

        We don't assert on the *exact* header (the standard CORSMiddleware
        rejects unconfigured origins silently — no Allow-Origin header at all
        — which is the correct behaviour). We assert the middleware did NOT
        echo the third-party origin as if it were trusted.
        """
        resp = await async_client.get(
            "/api/projects",
            headers={"Origin": "https://wordpress.example.com"},
        )
        # Either no Allow-Origin header (CORSMiddleware silently rejects) or
        # one that matches the dev allowlist — never the third-party origin.
        ao = resp.headers.get("Access-Control-Allow-Origin", "")
        assert ao != "https://wordpress.example.com"


# ═══════════════════════════════════════════════════════════════════════════════
# /api/embed/config
# ═══════════════════════════════════════════════════════════════════════════════

class TestEmbedConfigEndpoint:
    """Drives the dashboard embed-snippet generator. Must work without auth."""

    @pytest.mark.asyncio
    async def test_returns_api_and_widget_urls(self, async_client: AsyncClient):
        """Defaults: widget_base falls back to api_base when no override set."""
        resp = await async_client.get("/api/embed/config")
        assert resp.status_code == 200
        data = resp.json()
        assert "api_base" in data
        assert "widget_base" in data
        assert "widget_script_url" in data
        # No trailing slash on either base — string-concat must work.
        assert not data["api_base"].endswith("/")
        assert not data["widget_base"].endswith("/")
        # The script URL is widget_base + /widget.v1.js
        assert data["widget_script_url"] == f"{data['widget_base']}/widget.v1.js"

    @pytest.mark.asyncio
    async def test_widget_base_override_takes_precedence(self, async_client: AsyncClient):
        """Setting WIDGET_BASE_URL splits widget.botgpt.com from api.botgpt.com."""
        from server.config import get_settings
        s = get_settings()
        original_widget = s.widget_base_url
        original_public = s.public_base_url
        try:
            s.widget_base_url = "https://widget.botgpt.com/"
            s.public_base_url = "https://api.botgpt.com/"
            resp = await async_client.get("/api/embed/config")
            data = resp.json()
            assert data["api_base"] == "https://api.botgpt.com"
            assert data["widget_base"] == "https://widget.botgpt.com"
            assert data["widget_script_url"] == "https://widget.botgpt.com/widget.v1.js"
        finally:
            s.widget_base_url = original_widget
            s.public_base_url = original_public

    @pytest.mark.asyncio
    async def test_no_auth_required(self, async_client: AsyncClient):
        """Public endpoint — dashboard bundle has no token at first load.

        Calling without an Authorization header must succeed.
        """
        resp = await async_client.get("/api/embed/config")
        assert resp.status_code == 200


# ═══════════════════════════════════════════════════════════════════════════════
# widget.v1.js CORS / CORP headers
# ═══════════════════════════════════════════════════════════════════════════════

class TestWidgetScriptHeaders:
    """The script gets loaded by a <script src> tag on a third-party origin.
    Chrome's Cross-Origin Read Blocking (CORB) refuses application/javascript
    cross-origin unless CORP: cross-origin is set."""

    @pytest.mark.asyncio
    async def test_widget_v1_js_sends_corp_cross_origin(self, async_client: AsyncClient):
        resp = await async_client.get(
            "/widget.v1.js",
            headers={"Origin": "https://customer.example.com"},
        )
        # 200 (FileResponse) or 304 (ETag match) — either way the header must be present.
        assert resp.status_code in (200, 304)
        assert resp.headers.get("Cross-Origin-Resource-Policy") == "cross-origin"

    @pytest.mark.asyncio
    async def test_widget_v1_js_etags_independently_of_corp_header(self, async_client: AsyncClient):
        """A conditional request that matches the ETag still carries CORP."""
        # First fetch to obtain the ETag.
        r1 = await async_client.get("/widget.v1.js")
        assert r1.status_code == 200
        etag = r1.headers.get("ETag")
        assert etag, "widget.v1.js must return an ETag for the 304 short-circuit"

        # Second fetch with If-None-Match — should be 304 and still carry CORP.
        r2 = await async_client.get(
            "/widget.v1.js",
            headers={"If-None-Match": etag, "Origin": "https://customer.example.com"},
        )
        assert r2.status_code == 304
        assert r2.headers.get("Cross-Origin-Resource-Policy") == "cross-origin"


# ═══════════════════════════════════════════════════════════════════════════════
# widget_handoff allowed_origins enforcement
# ═══════════════════════════════════════════════════════════════════════════════

class TestWidgetHandoffOriginGate:
    """widget_handoff must mirror widget_query's per-project allowlist check
    or a malicious site can populate any project's inbox with handoff rows."""

    def _make_pool(self, owner_row: dict):
        conn = MagicMock()
        conn.fetchrow = AsyncMock(return_value=owner_row)
        conn.fetch = AsyncMock(return_value=[])
        conn.execute = AsyncMock(return_value="INSERT 0 1")
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=conn)
        ctx.__aexit__ = AsyncMock(return_value=False)
        pool = MagicMock()
        pool.acquire = MagicMock(return_value=ctx)
        pool._conn = conn
        return pool

    @pytest.mark.asyncio
    async def test_origin_not_in_allowlist_is_403(self, async_client: AsyncClient):
        """Allowlist set, request origin not in it → 403, no DB write."""
        owner_row = {
            "user_id": TEST_USER_ID,
            "project_name": "P",
            "owner_email": "o@x.com",
            "handoff_enabled": True,
            "handoff_triggers": ["x"],
            "allowed_origins": ["mybusiness.com"],
        }
        pool = self._make_pool(owner_row)
        with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
             patch("server.routes.widget_public.check_feature_access", AsyncMock()):
            resp = await async_client.post(
                "/api/widget/handoff",
                json={"project_id": str(TEST_PROJECT_ID), "email": "u@e.com"},
                headers={"Origin": "https://attacker.example.com"},
            )
        assert resp.status_code == 403
        assert "domain" in resp.json()["detail"].lower()
        # No INSERT — the origin gate fires before any of the downstream gates.
        assert all(
            "INSERT INTO handoff_requests" not in (c.args[0] if c.args else "")
            for c in pool._conn.execute.await_args_list
        )

    @pytest.mark.asyncio
    async def test_empty_allowlist_means_allow_anywhere(self, async_client: AsyncClient):
        """Back-compat: empty allowed_origins list means 'allow all'."""
        owner_row = {
            "user_id": TEST_USER_ID,
            "project_name": "P",
            "owner_email": "o@x.com",
            "handoff_enabled": True,
            "handoff_triggers": ["x"],
            "allowed_origins": [],   # ← empty
        }
        pool = self._make_pool(owner_row)
        with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
             patch("server.routes.widget_public.check_feature_access", AsyncMock()):
            resp = await async_client.post(
                "/api/widget/handoff",
                json={"project_id": str(TEST_PROJECT_ID), "email": "u@e.com"},
                headers={"Origin": "https://anything.example.com"},
            )
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_subdomain_of_allowed_origin_is_accepted(self, async_client: AsyncClient):
        """shop.mybusiness.com matches allowlist entry mybusiness.com."""
        owner_row = {
            "user_id": TEST_USER_ID,
            "project_name": "P",
            "owner_email": "o@x.com",
            "handoff_enabled": True,
            "handoff_triggers": ["x"],
            "allowed_origins": ["mybusiness.com"],
        }
        pool = self._make_pool(owner_row)
        with patch("server.routes.widget_public.get_pool", AsyncMock(return_value=pool)), \
             patch("server.routes.widget_public.check_feature_access", AsyncMock()):
            resp = await async_client.post(
                "/api/widget/handoff",
                json={"project_id": str(TEST_PROJECT_ID), "email": "u@e.com"},
                headers={"Origin": "https://shop.mybusiness.com"},
            )
        assert resp.status_code == 200
