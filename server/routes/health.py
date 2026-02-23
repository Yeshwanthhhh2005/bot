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
    """
    db_ok = await check_db()
    payload: dict[str, Any] = {
        "ok": db_ok,
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "database": "connected" if db_ok else "disconnected",
    }
    if not db_ok:
        return JSONResponse(payload, status_code=status.HTTP_503_SERVICE_UNAVAILABLE)
    return JSONResponse(payload)
