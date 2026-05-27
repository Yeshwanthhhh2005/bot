"""Specific Questions — hardcoded Q&A pairs that bypass the LLM.

CRUD endpoints, scoped per project. The pipeline (see
``server.channels.pipeline``) calls ``_lookup_canned_answer`` before
embedding/LLM, which uses a normalised exact-match against the question
text or any of the variants.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from server.auth import TokenData, get_current_user
from server.database import get_pool
from server.permissions import check_project_permission
from server.cache import widget_config_cache, query_cache

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects", tags=["specific-questions"])

# Limits — tight enough that the pipeline's in-process match cache stays cheap.
MAX_VARIANTS = 20
MAX_QUESTION_LEN = 300
MAX_ANSWER_LEN = 4000


# ── Models ──────────────────────────────────────────────────────────────────

class SpecificQuestionIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=MAX_QUESTION_LEN)
    answer: str = Field(..., min_length=1, max_length=MAX_ANSWER_LEN)
    variants: list[str] = Field(default_factory=list, max_length=MAX_VARIANTS)

    @field_validator("question", "answer")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("cannot be empty")
        return v

    @field_validator("variants")
    @classmethod
    def _clean_variants(cls, v: list[str]) -> list[str]:
        cleaned = []
        for s in v or []:
            s = (s or "").strip()
            if s and len(s) <= MAX_QUESTION_LEN:
                cleaned.append(s)
        return cleaned


class SpecificQuestionUpdate(BaseModel):
    question: Optional[str] = Field(default=None, max_length=MAX_QUESTION_LEN)
    answer: Optional[str] = Field(default=None, max_length=MAX_ANSWER_LEN)
    variants: Optional[list[str]] = Field(default=None, max_length=MAX_VARIANTS)


class SpecificQuestionOut(BaseModel):
    id: UUID
    question: str
    answer: str
    variants: list[str]
    created_at: str
    updated_at: str


def _row_to_out(row) -> SpecificQuestionOut:
    variants = row["variants"]
    if isinstance(variants, str):
        variants = json.loads(variants)
    return SpecificQuestionOut(
        id=row["id"],
        question=row["question"],
        answer=row["answer"],
        variants=list(variants or []),
        created_at=row["created_at"].isoformat() if isinstance(row["created_at"], datetime) else str(row["created_at"]),
        updated_at=row["updated_at"].isoformat() if isinstance(row["updated_at"], datetime) else str(row["updated_at"]),
    )


async def _invalidate_caches(project_id: UUID) -> None:
    """Drop both widget_config and query caches so the next request picks up
    the new canned-answer set immediately. Quietly swallows failures — the
    next TTL expiry would resolve any stale entries anyway."""
    try:
        await widget_config_cache.adelete(str(project_id))
    except Exception:
        pass
    try:
        await query_cache.adelete_prefix(f"q:{project_id}:")
    except Exception:
        pass


# ── Routes ──────────────────────────────────────────────────────────────────

@router.get("/{project_id}/specific-questions")
async def list_specific_questions(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """List every specific question for this project, newest first."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, question, answer, variants, created_at, updated_at
               FROM   specific_questions
               WHERE  project_id = $1
               ORDER  BY created_at DESC""",
            project_id,
        )
    return {"questions": [_row_to_out(r) for r in rows]}


@router.post("/{project_id}/specific-questions", response_model=SpecificQuestionOut, status_code=201)
async def create_specific_question(
    project_id: UUID,
    body: SpecificQuestionIn,
    current_user: TokenData = Depends(get_current_user),
) -> SpecificQuestionOut:
    """Add a new canned Q&A pair for this project."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """INSERT INTO specific_questions (project_id, question, answer, variants)
               VALUES ($1, $2, $3, $4::jsonb)
               RETURNING id, question, answer, variants, created_at, updated_at""",
            project_id, body.question, body.answer, json.dumps(body.variants),
        )

    await _invalidate_caches(project_id)
    logger.info("specific_question created project=%s", project_id)
    return _row_to_out(row)


@router.patch("/{project_id}/specific-questions/{question_id}", response_model=SpecificQuestionOut)
async def update_specific_question(
    project_id: UUID,
    question_id: UUID,
    body: SpecificQuestionUpdate,
    current_user: TokenData = Depends(get_current_user),
) -> SpecificQuestionOut:
    """Patch a canned Q&A pair (any subset of fields)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    updates: list[str] = []
    params: list = [question_id, project_id]
    if body.question is not None:
        q = (body.question or "").strip()
        if not q:
            raise HTTPException(422, detail="question cannot be empty")
        params.append(q)
        updates.append(f"question = ${len(params)}")
    if body.answer is not None:
        a = (body.answer or "").strip()
        if not a:
            raise HTTPException(422, detail="answer cannot be empty")
        params.append(a)
        updates.append(f"answer = ${len(params)}")
    if body.variants is not None:
        cleaned = [s.strip() for s in body.variants if s and s.strip()][:MAX_VARIANTS]
        params.append(json.dumps(cleaned))
        updates.append(f"variants = ${len(params)}::jsonb")

    if not updates:
        raise HTTPException(400, detail="No fields to update")

    updates.append("updated_at = now()")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"""UPDATE specific_questions
                SET {', '.join(updates)}
                WHERE id = $1 AND project_id = $2
                RETURNING id, question, answer, variants, created_at, updated_at""",
            *params,
        )
    if not row:
        raise HTTPException(404, detail="Specific question not found")
    await _invalidate_caches(project_id)
    return _row_to_out(row)


@router.delete("/{project_id}/specific-questions/{question_id}", status_code=200)
async def delete_specific_question(
    project_id: UUID,
    question_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    async with pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM specific_questions WHERE id = $1 AND project_id = $2",
            question_id, project_id,
        )
    if result == "DELETE 0":
        raise HTTPException(404, detail="Specific question not found")
    await _invalidate_caches(project_id)
    return {"ok": True}
