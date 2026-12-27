"""
Scheduled maintenance endpoint for serverless hosts.

On an always-on server, main.py's lifespan starts loops that sync URL
documents, retry stuck documents, deliver webhooks and purge old data. On
Vercel the instance scales to zero after a few minutes without traffic, so
those loops rarely get to run. Vercel Cron calls this endpoint instead (see
vercel.json), and it runs one pass of every job and waits for each to finish.

Auth: Vercel sends ``Authorization: Bearer $CRON_SECRET``. Any other caller
(an external scheduler, for more frequent runs) must send the same header.
With CRON_SECRET unset the endpoint is disabled.
"""
from __future__ import annotations

import hmac
import logging
import os
import time

from fastapi import APIRouter, HTTPException, Request

from server.database import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/internal/cron", tags=["internal"])


def _check_secret(request: Request) -> None:
    secret = (os.getenv("CRON_SECRET") or "").strip()
    if len(secret) < 16:
        # Unset or too short to be safe: refuse rather than run unauthenticated.
        raise HTTPException(404, detail="Not found")
    supplied = request.headers.get("authorization") or ""
    if not hmac.compare_digest(supplied.encode(), f"Bearer {secret}".encode()):
        raise HTTPException(401, detail="Unauthorized")


async def _step(name: str, coro, summary: dict) -> None:
    started = time.monotonic()
    try:
        result = await coro
        summary[name] = {"ok": True, "result": result}
    except Exception as exc:  # one failing job must not stop the others
        logger.exception("cron: step %s failed", name)
        summary[name] = {"ok": False, "error": type(exc).__name__}
    summary[name]["seconds"] = round(time.monotonic() - started, 2)


@router.api_route("/daily", methods=["GET", "POST"])
async def run_daily(request: Request) -> dict:
    """Run one pass of every periodic job. Safe to call more than once."""
    _check_secret(request)
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database unavailable") from None

    from server.retention import _run_once as run_retention_once
    from server.sync_worker import run_recovery_once, run_sync_once
    from server.webhooks import run_deliveries_once

    summary: dict = {}
    # Cheapest first, so a slow sync or recovery can't starve the purge and
    # subscription-expiry sweep if the request runs out of time.
    await _step("retention", run_retention_once(pool), summary)
    await _step("webhook_deliveries", run_deliveries_once(pool), summary)
    await _step("auto_sync", run_sync_once(pool), summary)
    await _step("recovery", run_recovery_once(pool, inline=True), summary)
    logger.info("cron: daily run finished: %s", summary)
    return {"status": "ok", "steps": summary}
