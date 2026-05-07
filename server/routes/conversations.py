"""
Phase B: Conversation history — chat sessions and messages.

POST /api/sessions                                        create session
GET  /api/sessions?project_id=                            list sessions (paginated)
GET  /api/sessions/{id}/messages                          get transcript
POST /api/sessions/{sid}/messages/{mid}/satisfaction      thumbs up/down
"""
from __future__ import annotations

import json
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from server.auth import TokenData, get_current_user
from server.database import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/sessions", tags=["conversations"])


class SessionOut(BaseModel):
    id: UUID
    project_id: UUID | None
    source: str
    metadata: dict
    created_at: str
    updated_at: str
    message_count: int = 0
    last_message: str | None = None


class MessageOut(BaseModel):
    id: UUID
    session_id: UUID
    role: str
    content: str
    sources: list = []
    satisfaction: int | None = None
    response_time_ms: int | None = None
    created_at: str


async def _verify_session_ownership(pool, session_id: UUID, user_id: UUID) -> None:
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT s.id FROM chat_sessions s
               JOIN projects p ON p.id = s.project_id
               WHERE s.id = $1 AND p.user_id = $2""",
            session_id, user_id,
        )
    if not row:
        raise HTTPException(404, detail="Session not found")


@router.post("", response_model=SessionOut)
async def create_session(
    project_id: UUID,
    source: str = "widget",
    current_user: TokenData = Depends(get_current_user),
) -> SessionOut:
    """Create a new chat session for a project."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        proj = await conn.fetchrow(
            "SELECT id FROM projects WHERE id = $1 AND user_id = $2",
            project_id, current_user.user_id,
        )
    if not proj:
        raise HTTPException(404, detail="Project not found")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO chat_sessions (project_id, source) VALUES ($1, $2) RETURNING *",
            project_id, source,
        )
    meta = row["metadata"]
    if isinstance(meta, str):
        meta = json.loads(meta)
    return SessionOut(
        id=row["id"],
        project_id=row["project_id"],
        source=row["source"],
        metadata=meta or {},
        created_at=row["created_at"].isoformat(),
        updated_at=row["updated_at"].isoformat(),
    )


@router.get("", response_model=dict)
async def list_sessions(
    project_id: UUID,
    limit: int = 20,
    offset: int = 0,
    days: int = 0,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """List chat sessions for a project, ordered by most recent.
    Optional `days` parameter filters to sessions updated within the last N days.
    """
    if limit < 1 or limit > 100:
        limit = 20
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        proj = await conn.fetchrow(
            "SELECT id FROM projects WHERE id = $1 AND user_id = $2",
            project_id, current_user.user_id,
        )
    if not proj:
        raise HTTPException(404, detail="Project not found")

    async with pool.acquire() as conn:
        if days > 0:
            total_row = await conn.fetchrow(
                "SELECT count(*) AS n FROM chat_sessions s WHERE s.project_id = $1 AND s.updated_at >= now() - $2 * interval '1 day'",
                project_id, days,
            )
            total = int(total_row["n"]) if total_row else 0
            rows = await conn.fetch(
                """SELECT s.*,
                      count(m.id) AS message_count,
                      (SELECT content FROM messages WHERE session_id = s.id ORDER BY created_at DESC LIMIT 1) AS last_message
                   FROM chat_sessions s
                   LEFT JOIN messages m ON m.session_id = s.id
                   WHERE s.project_id = $1 AND s.updated_at >= now() - $4 * interval '1 day'
                   GROUP BY s.id
                   ORDER BY s.updated_at DESC
                   LIMIT $2 OFFSET $3""",
                project_id, limit, offset, days,
            )
        else:
            total_row = await conn.fetchrow(
                "SELECT count(*) AS n FROM chat_sessions s WHERE s.project_id = $1", project_id
            )
            total = int(total_row["n"]) if total_row else 0
            rows = await conn.fetch(
                """SELECT s.*,
                      count(m.id) AS message_count,
                      (SELECT content FROM messages WHERE session_id = s.id ORDER BY created_at DESC LIMIT 1) AS last_message
                   FROM chat_sessions s
                   LEFT JOIN messages m ON m.session_id = s.id
                   WHERE s.project_id = $1
                   GROUP BY s.id
                   ORDER BY s.updated_at DESC
                   LIMIT $2 OFFSET $3""",
                project_id, limit, offset,
            )
    items = []
    for r in rows:
        meta = r["metadata"]
        if isinstance(meta, str):
            meta = json.loads(meta)
        items.append(SessionOut(
            id=r["id"],
            project_id=r["project_id"],
            source=r["source"],
            metadata=meta or {},
            created_at=r["created_at"].isoformat(),
            updated_at=r["updated_at"].isoformat(),
            message_count=r["message_count"],
            last_message=r["last_message"],
        ))
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/{session_id}/messages", response_model=list[MessageOut])
async def get_session_messages(
    session_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> list[MessageOut]:
    """Return all messages in a session ordered by time (transcript view)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await _verify_session_ownership(pool, session_id, current_user.user_id)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM messages WHERE session_id = $1 ORDER BY created_at ASC",
            session_id,
        )
    result = []
    for r in rows:
        src = r["sources"]
        if isinstance(src, str):
            src = json.loads(src)
        result.append(MessageOut(
            id=r["id"],
            session_id=r["session_id"],
            role=r["role"],
            content=r["content"],
            sources=src or [],
            satisfaction=r["satisfaction"],
            response_time_ms=r["response_time_ms"],
            created_at=r["created_at"].isoformat(),
        ))
    return result


class SatisfactionIn(BaseModel):
    satisfaction: int


@router.post("/{session_id}/messages/{message_id}/satisfaction")
async def rate_message(
    session_id: UUID,
    message_id: UUID,
    body: SatisfactionIn,
) -> dict:
    """Rate a bot message: satisfaction=1 (thumbs up) or -1 (thumbs down).
    No auth required — session_id + message_id UUIDs are the implicit token.
    Called from the embedded widget after each bot reply.
    """
    if body.satisfaction not in (1, -1):
        raise HTTPException(400, detail="satisfaction must be 1 or -1")
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        # Update + return enough context to fire the webhook (project_id, content)
        row = await conn.fetchrow(
            """UPDATE messages m SET satisfaction = $1
               FROM chat_sessions s
               WHERE m.id = $2 AND m.session_id = $3 AND s.id = m.session_id
               RETURNING s.project_id AS project_id, m.content AS content""",
            body.satisfaction, message_id, session_id,
        )
    if not row:
        raise HTTPException(404, detail="Message not found")

    # Fire on_negative_feedback webhook on thumbs-down (best-effort, fire-and-forget)
    if body.satisfaction == -1:
        try:
            import asyncio
            from server.webhooks import fire_webhooks_for_trigger
            asyncio.create_task(fire_webhooks_for_trigger(
                pool, row["project_id"], "on_negative_feedback",
                {
                    "session_id": str(session_id),
                    "message_id": str(message_id),
                    "answer": (row["content"] or "")[:2000],
                },
            ))
        except Exception:
            logger.exception("rate_message: on_negative_feedback fire failed")

    return {"ok": True}
