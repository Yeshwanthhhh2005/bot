"""
Health and status endpoints.
- GET /health, GET /status: simple { "status": "ok" } for load balancers and devs.
- GET /api/health: detailed health including DB connectivity.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

from server.config import get_settings
from server.database import check_db

router = APIRouter(tags=["health"])


@router.get("/health")
@router.get("/status")
def health_simple() -> dict[str, str]:
    """Simple health check: JSON { status: "ok" }. No DB dependency."""
    return {"status": "ok"}


@router.get("/api/health")
async def health_detailed() -> JSONResponse:
    """
    Detailed health: ok, timestamp, and database status (Neon or any Postgres).
    Returns 503 if DB is unreachable (e.g. for readiness probes).
    Includes message when DATABASE_URL is not set (per PDF checklist).
    """
    import logging
    import sys
    logger = logging.getLogger(__name__)
    logger.info("=== Health endpoint called ===")

    settings = get_settings()
    database_url_set = bool((settings.database_url or "").strip())
    db_ok = False
    if database_url_set:
        try:
            db_ok = await check_db()
            logger.info(f"check_db returned: {db_ok}")
        except Exception as e:
            logger.error(f"check_db raised exception: {type(e).__name__}: {e}")
            db_ok = False
    payload: dict[str, Any] = {
        "ok": db_ok,
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "database": "connected" if db_ok else "disconnected",
    }
    if not database_url_set:
        payload["message"] = "DATABASE_URL is not set. Add it to .env (project root) and restart the server."
    elif not db_ok:
        payload["message"] = "Database connection failed. Check DATABASE_URL and network."
    openai_set = bool((getattr(settings, "openai_api_key", "") or "").strip())
    payload["openai_configured"] = openai_set
    if not openai_set:
        payload["openai_message"] = "OPENAI_API_KEY is not set. Add it to .env for embeddings and chat."
    if not db_ok:
        return JSONResponse(payload, status_code=status.HTTP_503_SERVICE_UNAVAILABLE)
    return JSONResponse(payload)
