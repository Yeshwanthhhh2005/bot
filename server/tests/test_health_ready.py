"""
Tests for /health (liveness) and /ready (readiness).
"""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_returns_200_always(async_client: AsyncClient):
    """Liveness should never depend on the DB."""
    resp = await async_client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_status_alias_returns_200(async_client: AsyncClient):
    resp = await async_client.get("/status")
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_ready_returns_200_when_db_and_openai_ok(async_client: AsyncClient):
    """Readiness probe — happy path."""
    with patch("server.routes.health.check_db", AsyncMock(return_value=True)):
        resp = await async_client.get("/ready")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ready"] is True
    assert data["checks"]["database"] == "ok"


@pytest.mark.asyncio
async def test_ready_returns_503_when_db_unreachable(async_client: AsyncClient):
    """K8s/Railway readiness probes need 503 when DB is broken."""
    with patch("server.routes.health.check_db", AsyncMock(return_value=False)):
        resp = await async_client.get("/ready")
    assert resp.status_code == 503
    data = resp.json()
    assert data["ready"] is False
    assert data["checks"]["database"] == "unreachable"


@pytest.mark.asyncio
async def test_ready_returns_503_when_openai_key_missing(async_client: AsyncClient, monkeypatch):
    """A pod without OPENAI_API_KEY should fail readiness."""
    with patch("server.routes.health.check_db", AsyncMock(return_value=True)):
        monkeypatch.setattr(
            "server.routes.health.get_settings",
            lambda: type("S", (), {
                "database_url": "x",
                "openai_api_key": "",
            })(),
        )
        resp = await async_client.get("/ready")
    assert resp.status_code == 503
    assert resp.json()["checks"]["openai"] == "key_not_set"


@pytest.mark.asyncio
async def test_ready_returns_503_when_db_check_raises(async_client: AsyncClient):
    with patch("server.routes.health.check_db", AsyncMock(side_effect=RuntimeError("boom"))):
        resp = await async_client.get("/ready")
    assert resp.status_code == 503
    assert resp.json()["checks"]["database"] == "error"
