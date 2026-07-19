"""
Data retention worker.

Runs in the lifespan and periodically purges:

  - messages older than ``projects.retention_days`` (or the
    DEFAULT_RETENTION_DAYS setting) per project
  - tool_egress_log entries older than retention horizon (project-scoped)
  - audit_log entries older than retention horizon (project-scoped)
  - analytics.jsonl rotation (size-based; only when file storage is local)
  - expired pending_turns (every cycle — small, fixed query)

Retention is per-project. When ``retention_days`` is NULL on a project, the
global ``settings.default_retention_days`` applies; 0 means "never auto-purge".

The worker holds advisory lock 0x10001 so multiple replicas don't double-up.
Run interval is once per hour; first run is delayed 5 minutes after boot.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

_RETENTION_LOCK_ID = 0x10001
_RETENTION_INTERVAL_SECONDS = 3600  # 1 hour
_RETENTION_INITIAL_DELAY = 300       # 5 minutes


async def _purge_one_project(conn, project_id, days: int) -> dict[str, int]:
    """Delete rows older than ``days`` for one project. Returns row counts."""
    if days <= 0:
        return {}
    cutoff = f"NOW() - INTERVAL '{int(days)} days'"
    counts: dict[str, int] = {}

    # messages — join via chat_sessions for project scoping.
    result = await conn.execute(
        f"""DELETE FROM messages
            WHERE session_id IN (
                SELECT id FROM chat_sessions
                WHERE project_id = $1 AND created_at < {cutoff}
            )""",
        project_id,
    )
    counts["messages"] = _parse_pg_rowcount(result)

    # chat_sessions
    result = await conn.execute(
        f"""DELETE FROM chat_sessions
            WHERE project_id = $1 AND created_at < {cutoff}""",
        project_id,
    )
    counts["chat_sessions"] = _parse_pg_rowcount(result)

    # tool_executions / tool_egress_log / agentic_turns / audit_log
    for tbl in ("tool_executions", "tool_egress_log", "agentic_turns", "audit_log"):
        try:
            result = await conn.execute(
                f"DELETE FROM {tbl} WHERE project_id = $1 AND created_at < {cutoff}",
                project_id,
            )
            counts[tbl] = _parse_pg_rowcount(result)
        except Exception:
            # Table or column may not exist in every deployment.
            pass

    return counts


def _parse_pg_rowcount(status_string: str) -> int:
    # asyncpg returns "DELETE N" for DELETE statements.
    try:
        parts = status_string.split()
        return int(parts[-1])
    except Exception:
        return 0


async def _run_once(pool) -> None:
    from server.config import get_settings
    default_days = int(getattr(get_settings(), "default_retention_days", 0) or 0)

    async with pool.acquire() as conn:
        got = await conn.fetchval("SELECT pg_try_advisory_lock($1)", _RETENTION_LOCK_ID)
        if not got:
            logger.debug("retention: another replica holds the advisory lock; skipping")
            return
        try:
            projects = await conn.fetch(
                "SELECT id, COALESCE(retention_days, 0) AS retention_days FROM projects",
            )
            total: dict[str, int] = {}
            for row in projects:
                days = int(row["retention_days"]) or default_days
                if days <= 0:
                    continue
                counts = await _purge_one_project(conn, row["id"], days)
                for k, v in counts.items():
                    total[k] = total.get(k, 0) + v

            # Always evict expired pending_turns regardless of project policy.
            try:
                result = await conn.execute(
                    "DELETE FROM pending_turns WHERE expires_at < now()"
                )
                total["pending_turns"] = _parse_pg_rowcount(result)
            except Exception:
                pass

            # Downgrade paid subscriptions whose billing period lapsed without a
            # renewal. Runs here (under the advisory lock, hourly) so it catches
            # users who never revisit the dashboard; the billing endpoints
            # self-heal on demand for everyone else.
            try:
                from server.usage import expire_all_lapsed_subscriptions
                expired = await expire_all_lapsed_subscriptions(pool)
                if expired:
                    total["subscriptions_expired"] = expired
            except Exception:
                logger.exception("retention: subscription expiry sweep failed")

            if total:
                logger.info(
                    "retention: purge completed at %s — %s",
                    datetime.now(timezone.utc).isoformat(),
                    total,
                )
        finally:
            try:
                await conn.fetchval("SELECT pg_advisory_unlock($1)", _RETENTION_LOCK_ID)
            except Exception:
                logger.debug("retention: advisory_unlock failed", exc_info=True)


async def start_retention_worker(pool) -> asyncio.Task:
    """Spawn the periodic worker. Returns the Task for visibility."""
    from server.background import spawn

    async def _loop() -> None:
        await asyncio.sleep(_RETENTION_INITIAL_DELAY)
        while True:
            try:
                await _run_once(pool)
            except Exception:
                logger.exception("retention: cycle failed")
            await asyncio.sleep(_RETENTION_INTERVAL_SECONDS)

    return spawn(_loop(), name="retention-worker")


# ── analytics.jsonl rotation ─────────────────────────────────────────────────

_ANALYTICS_FILE = "analytics.jsonl"
_ANALYTICS_MAX_BYTES = 50 * 1024 * 1024  # 50 MB


def rotate_analytics_file_if_needed() -> None:
    """Truncate analytics.jsonl when it exceeds the cap. Synchronous; cheap."""
    try:
        if not os.path.exists(_ANALYTICS_FILE):
            return
        size = os.path.getsize(_ANALYTICS_FILE)
        if size < _ANALYTICS_MAX_BYTES:
            return
        # Keep the last 25% of the file so recent history isn't lost.
        keep = max(_ANALYTICS_MAX_BYTES // 4, 4096)
        with open(_ANALYTICS_FILE, "rb") as fh:
            fh.seek(-keep, os.SEEK_END)
            tail = fh.read()
        with open(_ANALYTICS_FILE, "wb") as fh:
            fh.write(tail)
        logger.info("retention: rotated analytics.jsonl from %d to %d bytes", size, len(tail))
    except Exception:
        logger.exception("retention: analytics.jsonl rotation failed")
