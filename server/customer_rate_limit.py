"""Per-customer agentic turn rate limiter — sliding 1-hour window.

Uses Redis sorted sets (via SlidingWindowLimiter) when REDIS_URL is configured;
falls back to a Postgres COUNT query against agentic_turns when Redis is unavailable.

The Redis path records the request at check-time (optimistic counting), which is
correct for rate-limiting purposes — once allowed, the turn is counted immediately.

The Postgres fallback counts completed turns, so a burst of concurrent requests
before any turn completes may temporarily exceed the limit; this is an acceptable
trade-off for single-process / no-Redis deployments.
"""
from __future__ import annotations

import logging
from uuid import UUID

logger = logging.getLogger(__name__)

_WINDOW_SECS = 3600  # 1 hour sliding window

# Shared Redis-backed limiter for customer-scoped keys
from server.middleware.rate_limit import SlidingWindowLimiter
_customer_limiter = SlidingWindowLimiter(window_secs=_WINDOW_SECS, key_prefix="rl:cust")


async def check_customer_agentic_rate_limit(
    pool,
    project_id: UUID,
    customer_id: UUID,
    limit: int,
) -> tuple[bool, int]:
    """Return (allowed, retry_after_seconds).

    Tries Redis first; on error or when Redis is not configured falls back to
    a Postgres COUNT over agentic_turns for the past hour.
    """
    from server.cache import _get_redis_client

    redis_client = _get_redis_client()
    key = f"{project_id}:{customer_id}"

    if redis_client is not None:
        try:
            return await _customer_limiter._redis_check(redis_client, key, limit)
        except Exception as exc:
            logger.warning(
                "Redis customer rate-limit error, falling back to Postgres: %s", exc
            )

    return await _postgres_check(pool, project_id, customer_id, limit)


async def _postgres_check(
    pool,
    project_id: UUID,
    customer_id: UUID,
    limit: int,
) -> tuple[bool, int]:
    """Count completed agentic turns in the last hour via agentic_turns table."""
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT
                    count(*) AS cnt,
                    EXTRACT(EPOCH FROM (
                        min(created_at) + INTERVAL '1 hour' - now()
                    ))::int AS retry_after
                FROM agentic_turns
                WHERE project_id = $1
                  AND customer_id = $2
                  AND created_at > now() - INTERVAL '1 hour'
                """,
                project_id,
                customer_id,
            )
        cnt = int(row["cnt"] or 0) if row else 0
        if cnt >= limit:
            raw_retry = int(row["retry_after"] or _WINDOW_SECS) if row else _WINDOW_SECS
            retry_after = max(1, raw_retry + 1)
            return False, retry_after
        return True, 0
    except Exception as exc:
        # Fail open — don't break the bot because of a missing table or DB hiccup
        logger.warning(
            "Postgres customer rate-limit check failed, allowing request: %s", exc
        )
        return True, 0
