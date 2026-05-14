"""
Health and status endpoints.
- GET /health, GET /status: simple { "status": "ok" } for load balancers and devs.
- GET /api/health: detailed health including DB connectivity.
- GET /health/deep: deep check — DB, OpenAI key, and disk space.
"""
from __future__ import annotations

import logging
import shutil
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

from server.config import get_settings
from server.database import check_db

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


@router.get("/health")
@router.get("/status")
def health_simple() -> dict[str, str]:
    """
    Liveness probe: returns 200 as long as the process is alive enough to
    serve HTTP. Use for Kubernetes ``livenessProbe`` / Docker HEALTHCHECK.
    """
    return {"status": "ok"}


@router.get("/ready")
async def health_ready() -> JSONResponse:
    """
    Readiness probe: returns 200 only when the service is actually able to
    handle traffic — DB pool reachable, critical config present. Returns
    503 otherwise so orchestrators stop routing requests to a degraded pod.
    """
    settings = get_settings()
    checks: dict[str, str] = {}
    ok = True

    if not (settings.database_url or "").strip():
        checks["database"] = "not_configured"
        ok = False
    else:
        try:
            db_ok = await check_db()
            checks["database"] = "ok" if db_ok else "unreachable"
            if not db_ok:
                ok = False
        except Exception as exc:
            logger.error("readiness: db check failed: %s", exc)
            checks["database"] = "error"
            ok = False

    if not (settings.openai_api_key or "").strip():
        checks["openai"] = "key_not_set"
        ok = False
    else:
        checks["openai"] = "ok"

    return JSONResponse(
        {"ready": ok, "checks": checks},
        status_code=status.HTTP_200_OK if ok else status.HTTP_503_SERVICE_UNAVAILABLE,
    )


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


@router.get("/health/deep")
async def health_deep() -> JSONResponse:
    """
    Deep health check: database, OpenAI API key, and upload disk space.
    Returns overall status: healthy | degraded | unhealthy.
    """
    settings = get_settings()
    checks: dict[str, str] = {}
    overall = "healthy"

    # ── Database ──────────────────────────────────────────────────────────────
    if not (settings.database_url or "").strip():
        checks["database"] = "not_configured"
        overall = "unhealthy"
    else:
        try:
            db_ok = await check_db()
            checks["database"] = "ok" if db_ok else "unreachable"
            if not db_ok:
                overall = "unhealthy"
        except Exception as exc:
            logger.error("health_deep: db check failed: %s", exc)
            checks["database"] = "error"
            overall = "unhealthy"

    # ── OpenAI API key ────────────────────────────────────────────────────────
    openai_key = (getattr(settings, "openai_api_key", "") or "").strip()
    if openai_key:
        checks["openai"] = "ok"
    else:
        checks["openai"] = "key_not_set"
        if overall == "healthy":
            overall = "degraded"

    # ── Disk space for uploads directory ─────────────────────────────────────
    try:
        uploads_path = getattr(settings, "upload_dir", "uploads") or "uploads"
        disk = shutil.disk_usage(uploads_path)
        free_gb = disk.free / (1024 ** 3)
        if free_gb < 1.0:
            checks["disk"] = f"low ({free_gb:.2f} GB free)"
            if overall == "healthy":
                overall = "degraded"
        else:
            checks["disk"] = f"ok ({free_gb:.1f} GB free)"
    except Exception as exc:
        logger.warning("health_deep: disk check failed: %s", exc)
        checks["disk"] = "check_failed"

    http_status = (
        status.HTTP_200_OK if overall == "healthy"
        else status.HTTP_503_SERVICE_UNAVAILABLE if overall == "unhealthy"
        else status.HTTP_200_OK  # degraded is still 200 — service is up
    )
    return JSONResponse(
        {
            "status": overall,
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "checks": checks,
        },
        status_code=http_status,
    )
