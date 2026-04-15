"""
Account management: data export (GDPR/CCPA) and account deletion.
"""
from __future__ import annotations

import json
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from server.auth import TokenData, get_current_user
from server.database import get_pool

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/account", tags=["account"])


@router.get("/export")
async def export_user_data(
    request: Request,
    current_user: TokenData = Depends(get_current_user),
):
    """GDPR Article 20: Data portability — export all user data as JSON."""
    pool = await get_pool()
    user_id = current_user.user_id
    data: dict = {"user_id": str(user_id), "email": current_user.email}

    async with pool.acquire() as conn:
        # Projects
        rows = await conn.fetch("SELECT * FROM projects WHERE user_id = $1", user_id)
        data["projects"] = [dict(r) for r in rows]
        project_ids = [r["id"] for r in rows]

        # Documents (across all projects)
        if project_ids:
            rows = await conn.fetch(
                "SELECT * FROM documents WHERE project_id = ANY($1::uuid[])", project_ids
            )
            data["documents"] = [dict(r) for r in rows]

            # Queries/conversations
            rows = await conn.fetch(
                "SELECT * FROM queries WHERE project_id = ANY($1::uuid[])", project_ids
            )
            data["queries"] = [dict(r) for r in rows]

            # Chat sessions & messages
            rows = await conn.fetch(
                "SELECT * FROM chat_sessions WHERE project_id = ANY($1::uuid[])", project_ids
            )
            data["chat_sessions"] = [dict(r) for r in rows]
            session_ids = [r["id"] for r in rows]

            if session_ids:
                rows = await conn.fetch(
                    "SELECT * FROM messages WHERE session_id = ANY($1::uuid[])", session_ids
                )
                data["messages"] = [dict(r) for r in rows]

            # Webhook actions
            rows = await conn.fetch(
                "SELECT * FROM webhook_actions WHERE project_id = ANY($1::uuid[])", project_ids
            )
            data["webhook_actions"] = [dict(r) for r in rows]

            # Custom actions
            rows = await conn.fetch(
                "SELECT * FROM custom_actions WHERE project_id = ANY($1::uuid[])", project_ids
            )
            data["custom_actions"] = [dict(r) for r in rows]

            # Contacts
            rows = await conn.fetch(
                "SELECT * FROM contacts WHERE project_id = ANY($1::uuid[])", project_ids
            )
            data["contacts"] = [dict(r) for r in rows]

            # Leads
            rows = await conn.fetch(
                "SELECT * FROM leads WHERE project_id = ANY($1::uuid[])", project_ids
            )
            data["leads"] = [dict(r) for r in rows]

        # Subscriptions
        rows = await conn.fetch("SELECT * FROM subscriptions WHERE user_id = $1", user_id)
        data["subscriptions"] = [dict(r) for r in rows]

        # Usage tracking
        rows = await conn.fetch("SELECT * FROM usage_tracking WHERE user_id = $1", user_id)
        data["usage_tracking"] = [dict(r) for r in rows]

        # API keys (metadata only — NOT the hash)
        rows = await conn.fetch(
            "SELECT id, name, project_id, created_at, last_used FROM api_keys WHERE user_id = $1",
            user_id,
        )
        data["api_keys"] = [dict(r) for r in rows]

        # Team memberships
        rows = await conn.fetch("SELECT * FROM team_members WHERE user_id = $1", user_id)
        data["team_memberships"] = [dict(r) for r in rows]

        # Audit log entries by this user
        rows = await conn.fetch(
            "SELECT * FROM audit_log WHERE user_id = $1 ORDER BY created_at DESC LIMIT 1000",
            user_id,
        )
        data["audit_log"] = [dict(r) for r in rows]

    def _default(obj):
        if hasattr(obj, "isoformat"):
            return obj.isoformat()
        if isinstance(obj, UUID):
            return str(obj)
        if isinstance(obj, bytes):
            return obj.hex()
        return str(obj)

    json_bytes = json.dumps(data, indent=2, default=_default).encode()
    return StreamingResponse(
        iter([json_bytes]),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="botgpt_data_export_{user_id}.json"'
        },
    )


@router.delete("")
async def delete_account(
    request: Request,
    current_user: TokenData = Depends(get_current_user),
):
    """GDPR Article 17: Right to erasure — delete all user data permanently.
    This action is irreversible.
    """
    pool = await get_pool()
    user_id = current_user.user_id
    doc_ids: list = []

    async with pool.acquire() as conn:
        async with conn.transaction():
            project_ids = [
                r["id"] for r in await conn.fetch(
                    "SELECT id FROM projects WHERE user_id = $1", user_id
                )
            ]

            if project_ids:
                # Collect document IDs now — the rows will be gone after cascade
                doc_ids = [
                    r["id"] for r in await conn.fetch(
                        "SELECT id FROM documents WHERE project_id = ANY($1::uuid[])", project_ids
                    )
                ]

                # knowledge_suggestions.published_document_id has no ON DELETE clause;
                # must be deleted before documents to avoid FK violation.
                await conn.execute(
                    "DELETE FROM knowledge_suggestions WHERE project_id = ANY($1::uuid[])",
                    project_ids,
                )

                # queries.project_id is ON DELETE SET NULL (not CASCADE);
                # delete explicitly so no orphaned query rows remain.
                await conn.execute(
                    "DELETE FROM queries WHERE project_id = ANY($1::uuid[])", project_ids
                )

                # Deleting projects cascades: documents → chunks/embeddings,
                # chat_sessions → messages, webhook_actions, custom_actions,
                # contacts, leads, channel_connections, channel_session_map,
                # handoff_requests, team_members, audit_log, api_keys (project-scoped).
                await conn.execute(
                    "DELETE FROM projects WHERE user_id = $1", user_id
                )

            # User-level data not covered by project cascade
            await conn.execute("DELETE FROM api_keys WHERE user_id = $1", user_id)
            await conn.execute("DELETE FROM team_members WHERE user_id = $1", user_id)
            await conn.execute("DELETE FROM subscriptions WHERE user_id = $1", user_id)
            await conn.execute("DELETE FROM usage_tracking WHERE user_id = $1", user_id)
            await conn.execute("DELETE FROM audit_log WHERE user_id = $1", user_id)
            await conn.execute("DELETE FROM users WHERE id = $1", user_id)

    # Delete uploaded files from storage after the DB transaction commits
    if doc_ids:
        from server.storage import get_storage
        storage = get_storage()
        for doc_id in doc_ids:
            try:
                await storage.delete_prefix(f"{doc_id}/")
            except Exception:
                logger.warning("Failed to delete storage files for doc_id=%s", doc_id)

    logger.info("Account deleted: user_id=%s", user_id)
    return {"detail": "Account and all associated data have been permanently deleted."}
