"""
Knowledge suggestion routes — Phase 8.

POST   /api/projects/{project_id}/suggestions/generate        — trigger generation
GET    /api/projects/{project_id}/suggestions                 — list (filterable by status)
PUT    /api/projects/{project_id}/suggestions/{id}            — approve / reject / edit
POST   /api/projects/{project_id}/suggestions/{id}/publish    — publish to knowledge base
"""
from __future__ import annotations

import logging
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel

from server.auth import get_current_user, TokenData
from server.database import get_pool
from server.permissions import check_project_permission

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}/suggestions", tags=["Suggestions"])


def _auth(token: TokenData = Depends(get_current_user)) -> TokenData:
    return token


async def _check(pool, user_id: UUID, project_id: UUID) -> None:
    await check_project_permission(pool, user_id, project_id, "manage_documents")


def _row_to_dict(row) -> dict:
    return {
        "id": str(row["id"]),
        "project_id": str(row["project_id"]),
        "topic": row["topic"],
        "sample_questions": list(row["sample_questions"] or []),
        "question_count": row["question_count"],
        "suggested_title": row["suggested_title"],
        "suggested_content": row["suggested_content"],
        "status": row["status"],
        "published_document_id": str(row["published_document_id"]) if row["published_document_id"] else None,
        "created_at": row["created_at"].isoformat() if row["created_at"] else None,
        "reviewed_at": row["reviewed_at"].isoformat() if row["reviewed_at"] else None,
    }


# ── Generate ──────────────────────────────────────────────────────────────────

@router.post("/generate", response_model=dict)
async def generate_suggestions(
    project_id: UUID,
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """Analyse low-confidence queries and generate draft FAQ suggestions."""
    await _check(pool, current_user.user_id, project_id)

    from server.knowledge_suggestions import generate_suggestions as _gen
    suggestions = await _gen(pool, project_id)
    return {"created": len(suggestions), "suggestions": suggestions}


# ── List ──────────────────────────────────────────────────────────────────────

@router.get("", response_model=dict)
async def list_suggestions(
    project_id: UUID,
    status: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    await _check(pool, current_user.user_id, project_id)

    valid_statuses = ("pending", "approved", "rejected", "published")
    if status and status not in valid_statuses:
        raise HTTPException(400, detail=f"status must be one of {valid_statuses}")

    async with pool.acquire() as conn:
        if status:
            rows = await conn.fetch(
                "SELECT * FROM knowledge_suggestions WHERE project_id = $1 AND status = $2 ORDER BY created_at DESC",
                project_id, status,
            )
        else:
            rows = await conn.fetch(
                "SELECT * FROM knowledge_suggestions WHERE project_id = $1 ORDER BY created_at DESC",
                project_id,
            )

    return {"items": [_row_to_dict(r) for r in rows]}


# ── Update ────────────────────────────────────────────────────────────────────

class SuggestionUpdate(BaseModel):
    status: Optional[str] = None
    suggested_title: Optional[str] = None
    suggested_content: Optional[str] = None


@router.put("/{suggestion_id}", response_model=dict)
async def update_suggestion(
    project_id: UUID,
    suggestion_id: UUID,
    body: SuggestionUpdate,
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    await _check(pool, current_user.user_id, project_id)

    if body.status and body.status not in ("pending", "approved", "rejected", "published"):
        raise HTTPException(400, detail="Invalid status value")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id FROM knowledge_suggestions WHERE id = $1 AND project_id = $2",
            suggestion_id, project_id,
        )
    if not row:
        raise HTTPException(404, detail="Suggestion not found")

    updates: list[str] = []
    params: list = [suggestion_id]

    if body.status is not None:
        params.append(body.status)
        updates.append(f"status = ${len(params)}")
        if body.status in ("approved", "rejected"):
            updates.append("reviewed_at = now()")
    if body.suggested_title is not None:
        params.append(body.suggested_title)
        updates.append(f"suggested_title = ${len(params)}")
    if body.suggested_content is not None:
        params.append(body.suggested_content)
        updates.append(f"suggested_content = ${len(params)}")

    if not updates:
        raise HTTPException(400, detail="Nothing to update")

    async with pool.acquire() as conn:
        updated = await conn.fetchrow(
            f"UPDATE knowledge_suggestions SET {', '.join(updates)} WHERE id = $1 RETURNING *",
            *params,
        )
    return _row_to_dict(updated)


# ── Publish ───────────────────────────────────────────────────────────────────

@router.post("/{suggestion_id}/publish", response_model=dict)
async def publish_suggestion(
    project_id: UUID,
    suggestion_id: UUID,
    background_tasks: BackgroundTasks,
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """
    Publish an approved suggestion as a new knowledge-base document.
    Creates a .txt document from the suggestion content, runs it through
    the normal chunking + embedding pipeline.
    """
    await _check(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        sugg = await conn.fetchrow(
            "SELECT * FROM knowledge_suggestions WHERE id = $1 AND project_id = $2",
            suggestion_id, project_id,
        )
    if not sugg:
        raise HTTPException(404, detail="Suggestion not found")
    if sugg["status"] == "published":
        raise HTTPException(400, detail="Already published")

    title = sugg["suggested_title"]
    content = sugg["suggested_content"]
    filename = f"faq_{str(suggestion_id)[:8]}.txt"
    file_content = f"{title}\n\n{content}\n"

    # Create document record
    async with pool.acquire() as conn:
        doc_row = await conn.fetchrow(
            """INSERT INTO documents (project_id, filename, status, stored_filename)
               VALUES ($1, $2, 'processing', $3)
               RETURNING id""",
            project_id, filename, filename,
        )
    document_id = doc_row["id"]

    # Save file to uploads directory
    try:
        from pathlib import Path
        from server.config import get_settings
        settings = get_settings()
        uploads_dir = Path(settings.uploads_dir or "uploads")
        doc_dir = uploads_dir / str(document_id)
        doc_dir.mkdir(parents=True, exist_ok=True)
        (doc_dir / filename).write_text(file_content, encoding="utf-8")
    except Exception:
        logger.exception("publish_suggestion: failed to write file for doc %s", document_id)
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE documents SET status = 'error', error_message = 'File write failed' WHERE id = $1",
                document_id,
            )
        raise HTTPException(500, detail="Failed to write document file")

    # Mark suggestion as published
    async with pool.acquire() as conn:
        await conn.execute(
            """UPDATE knowledge_suggestions
               SET status = 'published', published_document_id = $1, reviewed_at = now()
               WHERE id = $2""",
            document_id, suggestion_id,
        )

    # Trigger chunking + embedding in background
    async def _process():
        try:
            from server.ingestion import process_document
            await process_document(pool, document_id)
        except Exception:
            logger.exception("publish_suggestion: ingestion failed for doc %s", document_id)

    background_tasks.add_task(_process)

    return {
        "published": True,
        "document_id": str(document_id),
        "filename": filename,
    }
