"""
Phase 5: Public API for the embeddable widget (CORS-friendly, no auth).
GET /api/widget/config?project_id= returns bot_name, avatar_url, theme_color, welcome_message.
"""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from server.database import get_pool

router = APIRouter(tags=["widget"])

DEFAULT_PROJECT_ID = UUID("00000000-0000-0000-0000-000000000001")


class WidgetConfigPublic(BaseModel):
    bot_name: str
    avatar_url: str
    theme_color: str
    welcome_message: str


@router.get("/api/widget/config", response_model=WidgetConfigPublic)
async def get_widget_config_public(
    project_id: UUID | None = Query(default=None, description="Project ID; default project if omitted"),
) -> WidgetConfigPublic:
    """
    Public widget config for the embeddable chat. Used by widget.js to load
    bot name, avatar, theme color, welcome message. CORS allowed for any origin.
    """
    pid = project_id or DEFAULT_PROJECT_ID
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")
    async with (await pool.acquire()) as conn:
        row = await conn.fetchrow(
            "SELECT widget_config FROM projects WHERE id = $1",
            pid,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    cfg = row["widget_config"] or {}
    return WidgetConfigPublic(
        bot_name=cfg.get("bot_name", "Assistant"),
        avatar_url=cfg.get("avatar_url", ""),
        theme_color=cfg.get("theme_color", "#6366f1"),
        welcome_message=cfg.get("welcome_message", "Hi! How can I help you today?"),
    )
