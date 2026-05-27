"""Notifications: write + query helpers for the dashboard bell.

This module is the single place that creates notifications. Triggers across
the codebase (usage limits, widget config saves, handoff creation, document
training, etc.) call ``create_notification`` with a stable ``dedupe_key`` so
the same event firing repeatedly does not spam the user.

Design notes:

* Scoped per-user (the business owner). ``project_id`` is optional so account
  level events (e.g. "you've hit your message limit") still fit.
* ``dedupe_key`` + 30-minute window: a second insert with the same key within
  the window is silently dropped. This keeps "80% of your quota" from being
  written once per query.
* All writes are wrapped in try/except — notifications must never break the
  caller's primary action. We log and swallow.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Optional
from uuid import UUID

logger = logging.getLogger(__name__)

# How long the same dedupe_key suppresses re-inserts. Keeps the bell from
# firing on every single query that crosses a threshold.
DEDUPE_WINDOW_MINUTES = 30

VALID_CATEGORIES = {
    "limits", "widget", "handoff", "analytics",
    "customization", "training", "system",
}
VALID_SEVERITIES = {"info", "success", "warning", "error"}


async def create_notification(
    pool,
    *,
    user_id: UUID | str,
    category: str,
    title: str,
    description: Optional[str] = None,
    severity: str = "info",
    project_id: Optional[UUID | str] = None,
    link: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
    dedupe_key: Optional[str] = None,
) -> Optional[UUID]:
    """Insert a notification row. Returns the new id, or None if suppressed/errored.

    ``dedupe_key`` should be stable per logical event — e.g.
    ``"limits:threshold-80:<user_id>"`` — so the same threshold crossing more
    than once within DEDUPE_WINDOW_MINUTES doesn't write a duplicate row.
    """
    if category not in VALID_CATEGORIES:
        logger.warning("create_notification: bad category %r", category)
        return None
    if severity not in VALID_SEVERITIES:
        severity = "info"
    if not title:
        return None

    try:
        async with pool.acquire() as conn:
            if dedupe_key:
                existing = await conn.fetchval(
                    """SELECT 1 FROM notifications
                       WHERE user_id = $1 AND dedupe_key = $2
                         AND created_at > now() - ($3::text || ' minutes')::interval
                       LIMIT 1""",
                    user_id, dedupe_key, str(DEDUPE_WINDOW_MINUTES),
                )
                if existing:
                    return None

            row = await conn.fetchrow(
                """INSERT INTO notifications
                       (user_id, project_id, category, severity,
                        title, description, link, metadata, dedupe_key)
                   VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, $9)
                   RETURNING id""",
                user_id,
                project_id,
                category,
                severity,
                title[:200],
                (description or "")[:1000] or None,
                link,
                json.dumps(metadata or {}),
                dedupe_key,
            )
            return row["id"] if row else None
    except Exception:
        logger.exception("create_notification: insert failed user=%s category=%s",
                         user_id, category)
        return None


async def notify_project_owner(
    pool,
    project_id: UUID | str,
    **kwargs: Any,
) -> Optional[UUID]:
    """Look up a project's owner and create a notification for them.

    Convenience wrapper for triggers that have a ``project_id`` but no
    ``user_id`` handy (e.g. background document processors).
    """
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT user_id FROM projects WHERE id = $1",
                project_id,
            )
    except Exception:
        logger.exception("notify_project_owner: owner lookup failed pid=%s", project_id)
        return None
    if not row or not row["user_id"]:
        return None
    return await create_notification(
        pool,
        user_id=row["user_id"],
        project_id=project_id,
        **kwargs,
    )
