"""
Audit log utility for BotPlexus.
All writes are fire-and-forget: failures are logged but never raise.
"""
from __future__ import annotations

import json
import logging
from typing import Optional
from uuid import UUID

logger = logging.getLogger(__name__)


async def log_audit(
    pool,
    user_id: Optional[UUID],
    project_id: Optional[UUID],
    action: str,
    resource_type: str,
    resource_id: Optional[str] = None,
    details: Optional[dict] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> None:
    """
    Insert one audit log entry.  Never raises — failures are logged as warnings.

    Common action strings (not exhaustive):
      document.uploaded, document.deleted, document.reprocessed
      project.created, project.deleted, project.config_updated
      team.member_invited, team.member_removed, team.role_changed
      api_key.created, api_key.revoked
      webhook.created, webhook.deleted, webhook.tested
      billing.plan_changed, billing.subscription_canceled
      pii.detected
    """
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO audit_log
                   (user_id, project_id, action, resource_type, resource_id,
                    details, ip_address, user_agent)
                   VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7, $8)""",
                user_id,
                project_id,
                action,
                resource_type,
                resource_id,
                json.dumps(details or {}),
                ip_address,
                user_agent,
            )
    except Exception as exc:
        logger.warning("audit log failed action=%s: %s", action, exc)
