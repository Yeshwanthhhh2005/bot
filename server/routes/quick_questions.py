"""
Quick Questions API — manage the starter questions shown in the chat widget.

GET  /api/projects/{project_id}/quick-questions   → list current questions
PUT  /api/projects/{project_id}/quick-questions   → replace the full list
"""
from __future__ import annotations

import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from server.auth import TokenData, get_current_user
from server.database import get_pool
from server.permissions import check_project_permission
from server.cache import widget_config_cache

router = APIRouter(prefix="/api/projects", tags=["quick-questions"])

MAX_QUESTIONS = 10
MAX_QUESTION_LEN = 200


class QuickQuestionsOut(BaseModel):
    questions: list[str]


class QuickQuestionsIn(BaseModel):
    questions: list[str] = Field(..., max_length=MAX_QUESTIONS)


@router.get("/{project_id}/quick-questions", response_model=QuickQuestionsOut)
async def get_quick_questions(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> QuickQuestionsOut:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT chatbot_config FROM projects WHERE id = $1", project_id
        )
    if not row:
        raise HTTPException(404, detail="Project not found")

    raw = row["chatbot_config"]
    cfg: dict = json.loads(raw) if isinstance(raw, str) else (raw or {})
    return QuickQuestionsOut(questions=cfg.get("starter_questions", []) or [])


@router.put("/{project_id}/quick-questions", response_model=QuickQuestionsOut)
async def put_quick_questions(
    project_id: UUID,
    body: QuickQuestionsIn,
    current_user: TokenData = Depends(get_current_user),
) -> QuickQuestionsOut:
    # Validate each question length
    for q in body.questions:
        if len(q.strip()) == 0:
            raise HTTPException(422, detail="Questions cannot be empty")
        if len(q) > MAX_QUESTION_LEN:
            raise HTTPException(
                422,
                detail=f"Each question must be {MAX_QUESTION_LEN} characters or fewer",
            )

    cleaned = [q.strip() for q in body.questions if q.strip()]

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    patch = json.dumps({"starter_questions": cleaned})
    async with pool.acquire() as conn:
        result = await conn.execute(
            """
            UPDATE projects
            SET chatbot_config = COALESCE(chatbot_config, '{}'::jsonb) || $1::jsonb,
                updated_at = now()
            WHERE id = $2
            """,
            patch,
            project_id,
        )
    if result == "UPDATE 0":
        raise HTTPException(404, detail="Project not found")

    # Invalidate cached widget config so the next widget load picks up the change
    await widget_config_cache.adelete(str(project_id))

    return QuickQuestionsOut(questions=cleaned)
