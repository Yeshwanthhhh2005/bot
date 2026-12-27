"""
Webhook execution engine for BotPlexus.

Flow:
  fire_webhooks_for_trigger()
    → check trigger conditions
    → INSERT into webhook_deliveries (status='pending', next_retry_at=NOW())
    → background delivery worker picks it up every 30 s and sends with retry

Retry schedule (up to MAX_ATTEMPTS total):
  attempt 1: immediate
  attempt 2: +30 s
  attempt 3: +2 min
  permanent failure: status='failed', webhook_actions.last_error updated
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from uuid import UUID

logger = logging.getLogger(__name__)

_MAX_ATTEMPTS = 3
# Delay in seconds before retry N (index = attempts count immediately after failure)
_BACKOFF_SECONDS = [30, 120, 600]
# Seconds between delivery-worker wake-ups. Raised 30 → 1800 (30 min) so an
# idle database can auto-suspend (Neon free tier sleeps after ~5 min idle); the
# old 30s poll pinned the DB awake 24/7 and exhausted the monthly compute
# allowance. Override via WEBHOOK_POLL_SECONDS when real webhook latency matters.
_POLL_INTERVAL = int(os.getenv("WEBHOOK_POLL_SECONDS", "1800"))
_ADVISORY_LOCK_ID = 748329158  # unique int for this worker


# ── Plan limits ────────────────────────────────────────────────────────────────

_WEBHOOK_LIMITS: dict[str, int] = {
    "free":       0,
    "starter":    0,
    "growth":     3,
    "pro":        10,
    "business":   50,
    "scale":      9999,
    "enterprise": 9999,
}


def get_webhook_limit(plan_id: str) -> int:
    return _WEBHOOK_LIMITS.get(plan_id.lower(), 0)


# ── Main entry point ──────────────────────────────────────────────────────────

async def fire_webhooks_for_trigger(
    pool,
    project_id: UUID,
    trigger_type: str,
    payload: dict,
    trigger_context: dict | None = None,
) -> None:
    """
    Find all active webhooks for this project + trigger_type, evaluate conditions,
    and enqueue a webhook_deliveries record for each matching one.

    payload        : data sent in the HTTP request body
    trigger_context: extra data used only for condition evaluation (not forwarded)
        - on_keyword:        {"question": "user's question text"}
        - on_low_confidence: {"confidence": 0.18}
    """
    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT id, name, trigger_config
                   FROM webhook_actions
                   WHERE project_id = $1 AND trigger_type = $2 AND active = TRUE""",
                project_id, trigger_type,
            )
    except Exception:
        logger.exception("fire_webhooks_for_trigger: DB query failed project=%s", project_id)
        return

    ctx = trigger_context or {}
    for row in rows:
        config = row["trigger_config"] or {}
        if not _check_trigger_condition(trigger_type, config, ctx):
            continue

        body = {
            "event": trigger_type,
            "project_id": str(project_id),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": payload,
        }
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    """INSERT INTO webhook_deliveries (webhook_action_id, payload)
                       VALUES ($1, $2::jsonb)""",
                    row["id"], json.dumps(body),
                )
            logger.info(
                "webhook: enqueued delivery action=%s trigger=%s", row["id"], trigger_type
            )
        except Exception:
            logger.exception(
                "webhook: failed to enqueue delivery for action=%s", row["id"]
            )


# ── Condition checker ─────────────────────────────────────────────────────────

def _check_trigger_condition(trigger_type: str, config: dict, context: dict) -> bool:
    """Return True if the trigger's conditions are satisfied."""
    if trigger_type == "on_keyword":
        keywords = [k.lower() for k in config.get("keywords", [])]
        if not keywords:
            return False
        question = context.get("question", "").lower()
        match_mode = config.get("match_mode", "any")
        if match_mode == "all":
            return all(kw in question for kw in keywords)
        return any(kw in question for kw in keywords)

    if trigger_type == "on_low_confidence":
        threshold = float(config.get("threshold", 0.25))
        return float(context.get("confidence", 1.0)) < threshold

    # All other triggers: no condition — always fire
    return True


# ── Delivery executor ─────────────────────────────────────────────────────────

async def _send_delivery(pool, delivery) -> None:
    """
    Attempt one HTTP send for a delivery row.
    On success  → status='delivered', updates webhook_actions stats.
    On failure  → reschedule with backoff, or mark permanently failed.
    """
    from server.url_validation import validate_outbound_url

    delivery_id: UUID = delivery["id"]
    webhook_id: UUID = delivery["webhook_action_id"]
    attempts: int = delivery["attempts"]

    # Fetch the webhook's current URL/method/headers (may have changed since enqueue)
    async with pool.acquire() as conn:
        wh = await conn.fetchrow(
            "SELECT webhook_url, webhook_method, webhook_headers FROM webhook_actions WHERE id = $1",
            webhook_id,
        )
    if wh is None:
        # Webhook was deleted — drop the delivery silently
        async with pool.acquire() as conn:
            await conn.execute("DELETE FROM webhook_deliveries WHERE id = $1", delivery_id)
        return

    url: str = wh["webhook_url"]
    method: str = wh["webhook_method"]
    extra_headers: dict = dict(wh["webhook_headers"] or {})
    payload: dict = delivery["payload"]

    try:
        validate_outbound_url(url)
    except Exception as exc:
        # Invalid URL is a permanent error — no point retrying
        await _mark_failed(pool, delivery_id, webhook_id, attempts + 1, str(exc)[:500], permanent=True)
        return

    headers: dict[str, str] = {"Content-Type": "application/json"}
    for k, v in extra_headers.items():
        headers[str(k)] = str(v)

    new_attempts = attempts + 1
    try:
        from server.tools.safe_http import safe_request
        resp = await safe_request(
            method.upper() if method.upper() in ("PUT", "POST") else "POST",
            url,
            json=payload,
            headers=headers,
            timeout=10.0,
            follow_redirects=False,
            max_body_bytes=256 * 1024,
        )
        resp.raise_for_status()

        # ── Success ──────────────────────────────────────────────────────────
        async with pool.acquire() as conn:
            await conn.execute(
                """UPDATE webhook_deliveries
                   SET status = 'delivered', attempts = $1, last_error = NULL
                   WHERE id = $2""",
                new_attempts, delivery_id,
            )
            await conn.execute(
                """UPDATE webhook_actions
                   SET last_triggered_at = NOW(),
                       trigger_count     = trigger_count + 1,
                       last_error        = NULL,
                       updated_at        = NOW()
                   WHERE id = $1""",
                webhook_id,
            )
        logger.info("webhook: delivery %s succeeded (attempt %d)", delivery_id, new_attempts)

    except Exception as exc:
        err_str = str(exc)[:500]
        logger.warning(
            "webhook: delivery %s attempt %d/%d failed: %s",
            delivery_id, new_attempts, _MAX_ATTEMPTS, err_str,
        )
        permanent = new_attempts >= _MAX_ATTEMPTS
        await _mark_failed(pool, delivery_id, webhook_id, new_attempts, err_str, permanent=permanent)


async def _mark_failed(
    pool,
    delivery_id: UUID,
    webhook_id: UUID,
    attempts: int,
    error: str,
    *,
    permanent: bool,
) -> None:
    """Update delivery state after a failed attempt."""
    if permanent:
        async with pool.acquire() as conn:
            await conn.execute(
                """UPDATE webhook_deliveries
                   SET status = 'failed', attempts = $1, last_error = $2
                   WHERE id = $3""",
                attempts, error, delivery_id,
            )
            await conn.execute(
                "UPDATE webhook_actions SET last_error = $1, updated_at = NOW() WHERE id = $2",
                error, webhook_id,
            )
        logger.warning(
            "webhook: delivery %s permanently failed after %d attempt(s)", delivery_id, attempts
        )
    else:
        # Exponential backoff: index into _BACKOFF_SECONDS by attempts count
        idx = min(attempts - 1, len(_BACKOFF_SECONDS) - 1)
        delay = _BACKOFF_SECONDS[idx]
        async with pool.acquire() as conn:
            await conn.execute(
                """UPDATE webhook_deliveries
                   SET attempts      = $1,
                       last_error    = $2,
                       next_retry_at = NOW() + ($3 * INTERVAL '1 second')
                   WHERE id = $4""",
                attempts, error, delay, delivery_id,
            )
        logger.info(
            "webhook: delivery %s retry #%d scheduled in %ds", delivery_id, attempts, delay
        )


# ── Background delivery worker ────────────────────────────────────────────────

async def run_deliveries_once(pool) -> int:
    """Attempt up to 50 pending deliveries whose next_retry_at has passed.

    Returns how many were attempted (0 when another worker holds the advisory
    lock). The lock is taken and released on the same connection, because an
    advisory lock belongs to the database session that took it. Used by the
    loop below and by the scheduled cron endpoint (server/routes/cron.py).
    """
    async with pool.acquire() as lock_conn:
        locked = await lock_conn.fetchval(
            "SELECT pg_try_advisory_lock($1)", _ADVISORY_LOCK_ID
        )
        if not locked:
            logger.debug("webhook delivery: another worker holds the lock, skipping")
            return 0
        try:
            async with pool.acquire() as conn:
                rows = await conn.fetch(
                    """SELECT id, webhook_action_id, payload, attempts
                       FROM webhook_deliveries
                       WHERE status = 'pending'
                         AND next_retry_at <= NOW()
                         AND attempts < $1
                       ORDER BY next_retry_at
                       LIMIT 50""",
                    _MAX_ATTEMPTS,
                )
            if rows:
                logger.info(
                    "webhook delivery: dispatching %d pending delivery(s)", len(rows)
                )
                await asyncio.gather(
                    *(_send_delivery(pool, r) for r in rows),
                    return_exceptions=True,
                )
            return len(rows)
        finally:
            await lock_conn.execute(
                "SELECT pg_advisory_unlock($1)", _ADVISORY_LOCK_ID
            )


async def _delivery_loop(pool) -> None:
    """
    Wake every _POLL_INTERVAL seconds and run one delivery pass.

    Uses a PostgreSQL advisory lock so only one uvicorn worker runs deliveries
    at a time; other workers skip their cycle cleanly.
    """
    while True:
        await asyncio.sleep(_POLL_INTERVAL)
        try:
            await run_deliveries_once(pool)
        except Exception:
            logger.exception("webhook delivery: unhandled loop error")


async def start_delivery_worker(pool) -> None:
    """Create the webhook delivery background task. Call once from main.py lifespan."""
    asyncio.create_task(_delivery_loop(pool), name="webhook_delivery_loop")
    logger.info(
        "webhook delivery: worker started (poll=%ds, max_attempts=%d)",
        _POLL_INTERVAL, _MAX_ATTEMPTS,
    )
