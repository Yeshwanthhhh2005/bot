"""
Contact management endpoints — Phase 6 Cross-channel identity.

GET  /api/contacts                   — paginated list with search / channel filter
GET  /api/contacts/{id}              — contact detail + recent sessions
GET  /api/contacts/{id}/conversations — all sessions with message counts
PUT  /api/contacts/{id}              — update name / tags
GET  /api/contacts/export            — CSV download
"""
from __future__ import annotations

import csv
import io
import json
import logging
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from server.auth import get_current_user, TokenData
from server.database import get_pool
from server.permissions import check_project_permission

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/contacts", tags=["Contacts"])


# ── Helpers ───────────────────────────────────────────────────────────────────

def _auth(token: TokenData = Depends(get_current_user)) -> TokenData:
    return token


async def _resolve_project(
    pool,
    user_id: UUID,
    project_id: Optional[str],
) -> UUID:
    """Return UUID for the given project_id (or user default) after RBAC check."""
    if project_id:
        pid = UUID(project_id)
        await check_project_permission(pool, user_id, pid, "view_analytics")
        return pid
    # Default project
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT id FROM (
                   SELECT id, created_at FROM projects WHERE user_id = $1
                   UNION
                   SELECT p.id, p.created_at FROM projects p
                   JOIN team_members tm ON tm.project_id = p.id
                   WHERE tm.user_id = $1 AND tm.status = 'active'
               ) sub ORDER BY created_at ASC LIMIT 1""",
            user_id,
        )
    if not row:
        raise HTTPException(400, detail="No project found")
    return row["id"]


# ── Models ────────────────────────────────────────────────────────────────────

class ContactOut(BaseModel):
    id: str
    project_id: str
    email: Optional[str]
    phone: Optional[str]
    name: Optional[str]
    tags: List[str]
    metadata: dict
    first_seen_at: str
    last_seen_at: str
    conversation_count: int
    channels: List[str]


class ContactDetail(ContactOut):
    recent_sessions: list


class ContactUpdate(BaseModel):
    name: Optional[str] = None
    tags: Optional[List[str]] = None


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("", response_model=dict)
async def list_contacts(
    project_id: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    channel: Optional[str] = Query(None),
    since: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """List contacts with optional search (name/email/phone), channel filter, and since date."""
    pid = await _resolve_project(pool, current_user.user_id, project_id)
    offset = (page - 1) * limit

    conditions = ["c.project_id = $1"]
    params: list = [pid]

    if search:
        params.append(f"%{search.lower()}%")
        idx = len(params)
        conditions.append(
            f"(lower(c.email) LIKE ${idx} OR lower(c.name) LIKE ${idx} OR c.phone LIKE ${idx})"
        )

    if since:
        try:
            from datetime import datetime, timezone
            since_dt = datetime.fromisoformat(since.replace("Z", "+00:00"))
            params.append(since_dt)
            conditions.append(f"c.last_seen_at >= ${len(params)}")
        except ValueError:
            pass

    if channel:
        params.append(channel)
        idx = len(params)
        # Channels can come from two places:
        #   1. chat_sessions.source — populated for every session (e.g. 'widget')
        #   2. channel_session_map — populated for cross-channel adapters
        #      (whatsapp/slack/telegram/etc.).
        # Match either so the "widget" filter actually returns widget contacts.
        conditions.append(
            f"""EXISTS (
                SELECT 1 FROM chat_sessions cs
                WHERE cs.contact_id = c.id
                  AND (
                    cs.source = ${idx}
                    OR EXISTS (
                        SELECT 1 FROM channel_session_map csm
                        WHERE csm.session_id = cs.id AND csm.channel = ${idx}
                    )
                  )
            )"""
        )

    where = " AND ".join(conditions)
    params_count = list(params)

    async with pool.acquire() as conn:
        total_row = await conn.fetchrow(
            f"SELECT COUNT(*) FROM contacts c WHERE {where}",
            *params_count,
        )
        total = total_row[0] if total_row else 0

        params.append(limit)
        params.append(offset)
        rows = await conn.fetch(
            f"""SELECT
                    c.id, c.project_id, c.email, c.phone, c.name, c.tags,
                    c.metadata, c.first_seen_at, c.last_seen_at,
                    (SELECT COUNT(*) FROM chat_sessions cs WHERE cs.contact_id = c.id) AS conversation_count,
                    ARRAY(
                        SELECT DISTINCT ch FROM (
                            SELECT cs2.source AS ch FROM chat_sessions cs2 WHERE cs2.contact_id = c.id
                            UNION
                            SELECT csm.channel AS ch FROM channel_session_map csm
                                JOIN chat_sessions cs3 ON cs3.id = csm.session_id
                                WHERE cs3.contact_id = c.id
                        ) chs
                        WHERE ch IS NOT NULL
                    ) AS channels
                FROM contacts c
                WHERE {where}
                ORDER BY c.last_seen_at DESC
                LIMIT ${len(params) - 1} OFFSET ${len(params)}""",
            *params,
        )

    items = [
        {
            "id": str(r["id"]),
            "project_id": str(r["project_id"]),
            "email": r["email"],
            "phone": r["phone"],
            "name": r["name"],
            "tags": list(r["tags"] or []),
            "metadata": (
                json.loads(r["metadata"]) if isinstance(r["metadata"], str) else (r["metadata"] or {})
            ),
            "first_seen_at": r["first_seen_at"].isoformat(),
            "last_seen_at": r["last_seen_at"].isoformat(),
            "conversation_count": r["conversation_count"],
            "channels": list(r["channels"] or []),
        }
        for r in rows
    ]

    return {"items": items, "total": total, "page": page, "limit": limit}


@router.get("/stats", response_model=dict)
async def contact_stats(
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """
    Aggregate counts shown above the contacts table:
      - total contacts
      - distinct channels currently producing contacts
      - new contacts in the last 7 days

    Replaces the per-stat-card limit=1 list calls the frontend used to make.
    Routed BEFORE /{contact_id} so 'stats' is never parsed as a UUID.
    """
    from datetime import datetime, timedelta, timezone
    pid = await _resolve_project(pool, current_user.user_id, project_id)
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    async with pool.acquire() as conn:
        total = await conn.fetchval(
            "SELECT COUNT(*) FROM contacts WHERE project_id = $1", pid,
        )
        this_week = await conn.fetchval(
            "SELECT COUNT(*) FROM contacts WHERE project_id = $1 AND first_seen_at >= $2",
            pid, week_ago,
        )
        # Channels active: count distinct channel labels across both sources.
        channels_row = await conn.fetchval(
            """SELECT COUNT(DISTINCT ch) FROM (
                   SELECT cs.source AS ch
                   FROM chat_sessions cs
                   JOIN contacts c ON c.id = cs.contact_id
                   WHERE c.project_id = $1 AND cs.source IS NOT NULL
                   UNION
                   SELECT csm.channel AS ch
                   FROM channel_session_map csm
                   JOIN chat_sessions cs2 ON cs2.id = csm.session_id
                   JOIN contacts c2 ON c2.id = cs2.contact_id
                   WHERE c2.project_id = $1 AND csm.channel IS NOT NULL
               ) sub""",
            pid,
        )
    return {
        "total": int(total or 0),
        "this_week": int(this_week or 0),
        "channels_active": int(channels_row or 0),
    }


@router.get("/export")
async def export_contacts(
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """Export all contacts as CSV."""
    pid = await _resolve_project(pool, current_user.user_id, project_id)
    await check_project_permission(pool, current_user.user_id, pid, "export")

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT c.id, c.email, c.phone, c.name, c.tags,
                      c.first_seen_at, c.last_seen_at,
                      (SELECT COUNT(*) FROM chat_sessions cs WHERE cs.contact_id = c.id) AS conversation_count,
                      ARRAY(
                          SELECT DISTINCT csm.channel FROM channel_session_map csm
                          JOIN chat_sessions cs2 ON cs2.id = csm.session_id
                          WHERE cs2.contact_id = c.id
                      ) AS channels
               FROM contacts c
               WHERE c.project_id = $1
               ORDER BY c.last_seen_at DESC""",
            pid,
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["id", "name", "email", "phone", "tags", "channels", "conversations", "first_seen", "last_seen"])
    for r in rows:
        writer.writerow([
            str(r["id"]),
            r["name"] or "",
            r["email"] or "",
            r["phone"] or "",
            ",".join(r["tags"] or []),
            ",".join(r["channels"] or []),
            r["conversation_count"],
            r["first_seen_at"].isoformat(),
            r["last_seen_at"].isoformat(),
        ])

    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=contacts.csv"},
    )


@router.get("/{contact_id}", response_model=dict)
async def get_contact(
    contact_id: UUID,
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """Get a single contact with recent sessions."""
    pid = await _resolve_project(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT c.id, c.project_id, c.email, c.phone, c.name, c.tags,
                      c.metadata, c.first_seen_at, c.last_seen_at,
                      (SELECT COUNT(*) FROM chat_sessions cs WHERE cs.contact_id = c.id) AS conversation_count,
                      ARRAY(
                          SELECT DISTINCT csm.channel FROM channel_session_map csm
                          JOIN chat_sessions cs2 ON cs2.id = csm.session_id
                          WHERE cs2.contact_id = c.id
                      ) AS channels
               FROM contacts c
               WHERE c.id = $1 AND c.project_id = $2""",
            contact_id, pid,
        )
        if not row:
            raise HTTPException(404, detail="Contact not found")

        sessions = await conn.fetch(
            """SELECT cs.id, cs.source, cs.created_at, cs.updated_at,
                      (SELECT COUNT(*) FROM messages m WHERE m.session_id = cs.id) AS message_count
               FROM chat_sessions cs
               WHERE cs.contact_id = $1
               ORDER BY cs.updated_at DESC
               LIMIT 10""",
            contact_id,
        )

    return {
        "id": str(row["id"]),
        "project_id": str(row["project_id"]),
        "email": row["email"],
        "phone": row["phone"],
        "name": row["name"],
        "tags": list(row["tags"] or []),
        "metadata": (
            json.loads(row["metadata"]) if isinstance(row["metadata"], str) else (row["metadata"] or {})
        ),
        "first_seen_at": row["first_seen_at"].isoformat(),
        "last_seen_at": row["last_seen_at"].isoformat(),
        "conversation_count": row["conversation_count"],
        "channels": list(row["channels"] or []),
        "recent_sessions": [
            {
                "id": str(s["id"]),
                "source": s["source"],
                "created_at": s["created_at"].isoformat(),
                "updated_at": s["updated_at"].isoformat(),
                "message_count": s["message_count"],
            }
            for s in sessions
        ],
    }


@router.get("/{contact_id}/conversations", response_model=dict)
async def get_contact_conversations(
    contact_id: UUID,
    project_id: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """All sessions for a contact, paginated."""
    pid = await _resolve_project(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        # Verify ownership
        exists = await conn.fetchrow(
            "SELECT id FROM contacts WHERE id = $1 AND project_id = $2",
            contact_id, pid,
        )
        if not exists:
            raise HTTPException(404, detail="Contact not found")

        total_row = await conn.fetchrow(
            "SELECT COUNT(*) FROM chat_sessions WHERE contact_id = $1", contact_id
        )
        total = total_row[0] if total_row else 0

        offset = (page - 1) * limit
        rows = await conn.fetch(
            """SELECT cs.id, cs.source, cs.created_at, cs.updated_at,
                      (SELECT COUNT(*) FROM messages m WHERE m.session_id = cs.id) AS message_count,
                      (SELECT content FROM messages m WHERE m.session_id = cs.id AND m.role = 'user'
                       ORDER BY m.created_at ASC LIMIT 1) AS first_message
               FROM chat_sessions cs
               WHERE cs.contact_id = $1
               ORDER BY cs.updated_at DESC
               LIMIT $2 OFFSET $3""",
            contact_id, limit, offset,
        )

    items = [
        {
            "id": str(r["id"]),
            "source": r["source"],
            "created_at": r["created_at"].isoformat(),
            "updated_at": r["updated_at"].isoformat(),
            "message_count": r["message_count"],
            "first_message": r["first_message"],
        }
        for r in rows
    ]
    return {"items": items, "total": total, "page": page, "limit": limit}


@router.put("/{contact_id}", response_model=dict)
async def update_contact(
    contact_id: UUID,
    body: ContactUpdate,
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """Update a contact's name and/or tags."""
    pid = await _resolve_project(pool, current_user.user_id, project_id)
    await check_project_permission(pool, current_user.user_id, pid, "manage_documents")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id FROM contacts WHERE id = $1 AND project_id = $2",
            contact_id, pid,
        )
        if not row:
            raise HTTPException(404, detail="Contact not found")

        updates: list[str] = []
        params: list = [contact_id]

        if body.name is not None:
            params.append(body.name)
            updates.append(f"name = ${len(params)}")
        if body.tags is not None:
            params.append(body.tags)
            updates.append(f"tags = ${len(params)}")

        if not updates:
            raise HTTPException(400, detail="Nothing to update")

        updated = await conn.fetchrow(
            f"UPDATE contacts SET {', '.join(updates)} WHERE id = $1 RETURNING id, name, tags",
            *params,
        )

    return {
        "id": str(updated["id"]),
        "name": updated["name"],
        "tags": list(updated["tags"] or []),
    }
