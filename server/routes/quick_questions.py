"""
Quick Questions API — manage the starter questions shown in the chat widget.

GET  /api/projects/{project_id}/quick-questions   → list current questions
PUT  /api/projects/{project_id}/quick-questions   → replace the full list

Storage shape evolved from ``["str", ...]`` to ``[{"question": str,
"answer": Optional[str]}, ...]`` so each chip can optionally carry a
hardcoded answer that bypasses the LLM. Legacy string entries are still
read transparently — they're normalised to ``{question: str, answer:
null}`` on the way out so the dashboard always sees the new shape.
"""
from __future__ import annotations

import json
import logging
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from server.auth import TokenData, get_current_user
from server.database import get_pool
from server.permissions import check_project_permission
from server.cache import widget_config_cache, query_cache

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/projects", tags=["quick-questions"])

MAX_QUESTIONS = 10
MAX_QUESTION_LEN = 200
MAX_ANSWER_LEN = 4000


class QuickQuestionItem(BaseModel):
    question: str = Field(..., min_length=1, max_length=MAX_QUESTION_LEN)
    answer: Optional[str] = Field(default=None, max_length=MAX_ANSWER_LEN)

    @field_validator("question")
    @classmethod
    def _strip_question(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("question cannot be empty")
        return v

    @field_validator("answer")
    @classmethod
    def _strip_answer(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v = v.strip()
        return v or None


class QuickQuestionsOut(BaseModel):
    questions: list[QuickQuestionItem]


class QuickQuestionsIn(BaseModel):
    questions: list[QuickQuestionItem] = Field(..., max_length=MAX_QUESTIONS)


def _normalise_loaded(raw_list) -> list[dict]:
    """Translate either legacy string entries or new object entries into the
    canonical ``[{question, answer}]`` shape returned to the dashboard."""
    out: list[dict] = []
    for entry in raw_list or []:
        if isinstance(entry, str):
            q = entry.strip()
            if q:
                out.append({"question": q, "answer": None})
        elif isinstance(entry, dict):
            q = (entry.get("question") or "").strip()
            if not q:
                continue
            a = entry.get("answer")
            a = a.strip() if isinstance(a, str) and a.strip() else None
            out.append({"question": q, "answer": a})
    return out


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
    return QuickQuestionsOut(
        questions=_normalise_loaded(cfg.get("starter_questions", []))
    )


@router.put("/{project_id}/quick-questions", response_model=QuickQuestionsOut)
async def put_quick_questions(
    project_id: UUID,
    body: QuickQuestionsIn,
    current_user: TokenData = Depends(get_current_user),
) -> QuickQuestionsOut:
    """Replace the entire starter-question list.

    Stored as ``[{question, answer?}]`` objects. The widget's public config
    endpoint still exposes them as strings (just ``.question``) so legacy
    widget bundles keep working; pipeline answer-lookup uses the full
    object shape via ``_lookup_quick_question_answer``.
    """
    cleaned: list[dict] = []
    for item in body.questions:
        q = item.question.strip()
        if not q:
            continue
        cleaned.append({"question": q, "answer": item.answer})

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

    # Invalidate caches: widget config so the next chat load sees the new
    # chips; response cache so a previously-cached LLM answer doesn't shadow
    # a newly-added hardcoded one.
    try:
        await widget_config_cache.adelete(str(project_id))
    except Exception:
        pass
    try:
        await query_cache.adelete_prefix(f"q:{project_id}:")
    except Exception:
        pass

    return QuickQuestionsOut(questions=_normalise_loaded(cleaned))
