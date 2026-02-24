"""
Projects API: list and manage projects (Phase 1). Phase 5: widget config. Phase 6: chatbot config.
"""
from __future__ import annotations

import json
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from server.database import get_pool

router = APIRouter(prefix="/api/projects", tags=["projects"])

# Default project ID (same as schema seed)
DEFAULT_PROJECT_ID = UUID("00000000-0000-0000-0000-000000000001")


class ProjectOut(BaseModel):
    id: UUID
    name: str


class WidgetConfigOut(BaseModel):
    """Phase 5: widget customization for embed (branding, colors, welcome message)."""
    bot_name: str = "Assistant"
    avatar_url: str = ""
    theme_color: str = "#6366f1"
    welcome_message: str = "Hi! How can I help you today?"


class WidgetConfigIn(BaseModel):
    bot_name: str = Field(default="Assistant", max_length=64)
    avatar_url: str = Field(default="", max_length=512)
    theme_color: str = Field(default="#6366f1", max_length=32)
    welcome_message: str = Field(default="Hi! How can I help you today?", max_length=500)


def _widget_from_row(row) -> WidgetConfigOut:
    cfg = row["widget_config"] or {}
    return WidgetConfigOut(
        bot_name=cfg.get("bot_name", "Assistant"),
        avatar_url=cfg.get("avatar_url", ""),
        theme_color=cfg.get("theme_color", "#6366f1"),
        welcome_message=cfg.get("welcome_message", "Hi! How can I help you today?"),
    )


@router.get("", response_model=list[ProjectOut])
async def list_projects() -> list[ProjectOut]:
    """
    List all projects. Phase 1: returns projects from DB (e.g. default project).
    Empty list if DB has none.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with (await pool.acquire()) as conn:
        rows = await conn.fetch(
            "SELECT id, name FROM projects ORDER BY created_at ASC"
        )
    return [ProjectOut(id=r["id"], name=r["name"]) for r in rows]


@router.get("/{project_id}/widget-config", response_model=WidgetConfigOut)
async def get_widget_config(project_id: UUID) -> WidgetConfigOut:
    """Phase 5: get widget customization for a project (dashboard)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with (await pool.acquire()) as conn:
        row = await conn.fetchrow(
            "SELECT widget_config FROM projects WHERE id = $1",
            project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    return _widget_from_row(row)


@router.put("/{project_id}/widget-config", response_model=WidgetConfigOut)
async def put_widget_config(project_id: UUID, body: WidgetConfigIn) -> WidgetConfigOut:
    """Phase 5: save widget customization (bot name, avatar, color, welcome message)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    cfg = {
        "bot_name": body.bot_name,
        "avatar_url": body.avatar_url,
        "theme_color": body.theme_color,
        "welcome_message": body.welcome_message,
    }
    async with (await pool.acquire()) as conn:
        await conn.execute(
            """
            UPDATE projects SET widget_config = $1::jsonb, updated_at = now()
            WHERE id = $2
            """,
            json.dumps(cfg),
            project_id,
        )
        row = await conn.fetchrow(
            "SELECT widget_config FROM projects WHERE id = $1",
            project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    return _widget_from_row(row)


# ---------- Phase 6: Chatbot config (greeting, fallback, personality, language) ----------

class ChatbotConfigOut(BaseModel):
    """Phase 6: chatbot behavior for prompts (greeting, fallback, personality, language)."""
    greeting: str = "Hi! How can I help you today?"
    fallback_answer: str = "I don't have enough information to answer that. Please try rephrasing or ask something covered in the uploaded documents."
    personality: str = "friendly"
    language: str = "en"


class ChatbotConfigIn(BaseModel):
    greeting: str = Field(default="Hi! How can I help you today?", max_length=500)
    fallback_answer: str = Field(default="", max_length=1000)
    personality: str = Field(default="friendly", max_length=64)
    language: str = Field(default="en", max_length=16)


def _chatbot_from_row(row) -> ChatbotConfigOut:
    cfg = row.get("chatbot_config") or {}
    default_fallback = "I don't have enough information to answer that. Please try rephrasing or ask something covered in the uploaded documents."
    return ChatbotConfigOut(
        greeting=cfg.get("greeting", "Hi! How can I help you today?"),
        fallback_answer=cfg.get("fallback_answer") or default_fallback,
        personality=cfg.get("personality", "friendly"),
        language=cfg.get("language", "en"),
    )


@router.get("/{project_id}/chatbot-config", response_model=ChatbotConfigOut)
async def get_chatbot_config(project_id: UUID) -> ChatbotConfigOut:
    """Phase 6: get chatbot behavior (greeting, fallback, personality, language)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with (await pool.acquire()) as conn:
        row = await conn.fetchrow(
            "SELECT chatbot_config FROM projects WHERE id = $1",
            project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    return _chatbot_from_row(row)


@router.put("/{project_id}/chatbot-config", response_model=ChatbotConfigOut)
async def put_chatbot_config(project_id: UUID, body: ChatbotConfigIn) -> ChatbotConfigOut:
    """Phase 6: save chatbot behavior (influences RAG prompts)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    default_fallback = "I don't have enough information to answer that. Please try rephrasing or ask something covered in the uploaded documents."
    cfg = {
        "greeting": body.greeting,
        "fallback_answer": body.fallback_answer or default_fallback,
        "personality": body.personality,
        "language": body.language,
    }
    async with (await pool.acquire()) as conn:
        await conn.execute(
            """
            UPDATE projects SET chatbot_config = $1::jsonb, updated_at = now()
            WHERE id = $2
            """,
            json.dumps(cfg),
            project_id,
        )
        row = await conn.fetchrow(
            "SELECT chatbot_config FROM projects WHERE id = $1",
            project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    return _chatbot_from_row(row)
