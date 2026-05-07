"""
Projects API: list and manage projects (Phase 1). Phase 5: widget config. Phase 6: chatbot config.
"""
from __future__ import annotations

import json
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from server.auth import TokenData, get_current_user
from server.cache import query_cache, widget_config_cache
from server.css_sanitizer import sanitize_css as _sanitize_custom_css
from server.database import get_pool
from server.permissions import check_project_permission
from server.usage import check_agentic_allowed, check_project_limit

router = APIRouter(prefix="/api/projects", tags=["projects"])


class ProjectOut(BaseModel):
    id: UUID
    name: str
    bot_type: str = "rag_faq"
    agentic_model: str = "gpt-4o"
    per_customer_hourly_limit: int = 30
    strict_rules: bool = True


class WidgetConfigOut(BaseModel):
    """Widget customization: branding, colors, icon, theme."""
    bot_name: str = "Assistant"
    avatar_url: str = ""
    theme_color: str = "#6366f1"
    welcome_message: str = "Hi! How can I help you today?"
    icon_style: str = "message"
    icon_glow: bool = False
    chat_theme: str = "default"
    button_shape: str = "circle"
    button_size: str = "md"
    user_msg_color: str = ""
    bot_msg_color: str = ""
    bg_color: str = ""
    text_color: str = ""
    custom_css: Optional[str] = None


class WidgetConfigIn(BaseModel):
    bot_name: str = Field(default="Assistant", max_length=64)
    avatar_url: str = Field(default="", max_length=200000)  # allows base64 data URLs
    theme_color: str = Field(default="#6366f1", max_length=32)
    welcome_message: str = Field(default="Hi! How can I help you today?", max_length=500)
    icon_style: str = Field(default="message", max_length=32)
    icon_glow: bool = Field(default=False)
    chat_theme: str = Field(default="default", max_length=32)
    button_shape: str = Field(default="circle", max_length=32)
    button_size: str = Field(default="md", max_length=8)
    user_msg_color: str = Field(default="", max_length=32)
    bot_msg_color: str = Field(default="", max_length=32)
    bg_color: str = Field(default="", max_length=32)
    text_color: str = Field(default="", max_length=32)
    custom_css: Optional[str] = Field(default=None, max_length=50000)


def _widget_from_row(row) -> WidgetConfigOut:
    raw = row["widget_config"]
    cfg = json.loads(raw) if isinstance(raw, str) else (raw or {})
    return WidgetConfigOut(
        bot_name=cfg.get("bot_name", "Assistant"),
        avatar_url=cfg.get("avatar_url", ""),
        theme_color=cfg.get("theme_color", "#6366f1"),
        welcome_message=cfg.get("welcome_message", "Hi! How can I help you today?"),
        icon_style=cfg.get("icon_style", "message"),
        icon_glow=bool(cfg.get("icon_glow", False)),
        chat_theme=cfg.get("chat_theme", "default"),
        button_shape=cfg.get("button_shape", "circle"),
        button_size=cfg.get("button_size", "md"),
        user_msg_color=cfg.get("user_msg_color", ""),
        bot_msg_color=cfg.get("bot_msg_color", ""),
        bg_color=cfg.get("bg_color", ""),
        text_color=cfg.get("text_color", ""),
        custom_css=cfg.get("custom_css"),
    )


@router.get("", response_model=list[ProjectOut])
async def list_projects(
    current_user: TokenData = Depends(get_current_user),
) -> list[ProjectOut]:
    """List projects belonging to the authenticated user."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, name, bot_type, agentic_model, per_customer_hourly_limit, strict_rules FROM (
                   SELECT id, name, bot_type, agentic_model, per_customer_hourly_limit, strict_rules, created_at FROM projects WHERE user_id = $1
                   UNION
                   SELECT p.id, p.name, p.bot_type, p.agentic_model, p.per_customer_hourly_limit, p.strict_rules, p.created_at FROM projects p
                   JOIN team_members tm ON tm.project_id = p.id
                   WHERE tm.user_id = $1 AND tm.status = 'active'
               ) sub
               ORDER BY created_at ASC""",
            current_user.user_id,
        )
    return [
        ProjectOut(id=r["id"], name=r["name"], bot_type=r["bot_type"],
                   agentic_model=r["agentic_model"] or "gpt-4o",
                   per_customer_hourly_limit=int(r["per_customer_hourly_limit"] or 30),
                   strict_rules=bool(r["strict_rules"] if r["strict_rules"] is not None else True))
        for r in rows
    ]


class CreateProjectIn(BaseModel):
    name: str = Field(default="New Project", max_length=100)
    bot_type: str = Field(default="rag_faq", pattern="^(rag_faq|agentic)$")


@router.post("", response_model=ProjectOut)
async def create_project(
    body: CreateProjectIn,
    current_user: TokenData = Depends(get_current_user),
) -> ProjectOut:
    """D1: Create a new project (checks plan project limit)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_limit(pool, current_user.user_id)
    if body.bot_type == "agentic":
        await check_agentic_allowed(pool, current_user.user_id)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO projects (name, user_id, bot_type) VALUES ($1, $2, $3) RETURNING id, name, bot_type, agentic_model",
            body.name, current_user.user_id, body.bot_type,
        )
    if body.bot_type == "agentic":
        from server.analytics import log_event
        log_event("agentic_project_created", {
            "project_id": str(row["id"]),
            "user_id": str(current_user.user_id),
        })
    return ProjectOut(id=row["id"], name=row["name"], bot_type=row["bot_type"],
                      agentic_model=row["agentic_model"] or "gpt-4o")


class UpdateProjectIn(BaseModel):
    name: str = Field(..., max_length=100)


@router.put("/{project_id}", response_model=ProjectOut)
async def update_project(
    project_id: UUID,
    body: UpdateProjectIn,
    current_user: TokenData = Depends(get_current_user),
) -> ProjectOut:
    """D1: Rename a project."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE projects SET name=$1, updated_at=now() WHERE id=$2 RETURNING id, name",
            body.name, project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    return ProjectOut(id=row["id"], name=row["name"])


class ToggleBotTypeIn(BaseModel):
    bot_type: str = Field(..., pattern="^(rag_faq|agentic)$")


@router.patch("/{project_id}/bot-type", response_model=ProjectOut)
async def toggle_bot_type(
    project_id: UUID,
    body: ToggleBotTypeIn,
    current_user: TokenData = Depends(get_current_user),
) -> ProjectOut:
    """Switch a project between rag_faq and agentic mode."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")
    if body.bot_type == "agentic":
        from server.usage import check_agentic_allowed
        await check_agentic_allowed(pool, current_user.user_id)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE projects SET bot_type=$1, updated_at=now() WHERE id=$2 RETURNING id, name, bot_type",
            body.bot_type, project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    return ProjectOut(id=row["id"], name=row["name"], bot_type=row["bot_type"])


class AgenticModelIn(BaseModel):
    agentic_model: str = Field(..., pattern="^(gpt-4o|gpt-4o-mini|gpt-5)$")


@router.patch("/{project_id}/agentic-model", response_model=ProjectOut)
async def patch_agentic_model(
    project_id: UUID,
    body: AgenticModelIn,
    current_user: TokenData = Depends(get_current_user),
) -> ProjectOut:
    """Set the OpenAI model used by the agentic loop for this project."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")
    from server.usage import check_agentic_model_allowed
    await check_agentic_model_allowed(pool, current_user.user_id, body.agentic_model)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE projects SET agentic_model=$1, updated_at=now() WHERE id=$2 "
            "RETURNING id, name, bot_type, agentic_model",
            body.agentic_model, project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    return ProjectOut(id=row["id"], name=row["name"], bot_type=row["bot_type"],
                      agentic_model=row["agentic_model"])


class CustomerRateLimitIn(BaseModel):
    per_customer_hourly_limit: int = Field(..., ge=1, le=10000)


@router.patch("/{project_id}/customer-rate-limit", response_model=ProjectOut)
async def patch_customer_rate_limit(
    project_id: UUID,
    body: CustomerRateLimitIn,
    current_user: TokenData = Depends(get_current_user),
) -> ProjectOut:
    """Set the per-customer hourly agentic turn limit for this project."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE projects SET per_customer_hourly_limit=$1, updated_at=now() WHERE id=$2 "
            "RETURNING id, name, bot_type, agentic_model, per_customer_hourly_limit",
            body.per_customer_hourly_limit, project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    return ProjectOut(
        id=row["id"], name=row["name"], bot_type=row["bot_type"],
        agentic_model=row["agentic_model"] or "gpt-4o",
        per_customer_hourly_limit=int(row["per_customer_hourly_limit"] or 30),
    )


class StrictRulesIn(BaseModel):
    strict_rules: bool


@router.patch("/{project_id}/strict-rules", response_model=ProjectOut)
async def patch_strict_rules(
    project_id: UUID,
    body: StrictRulesIn,
    current_user: TokenData = Depends(get_current_user),
) -> ProjectOut:
    """Enable or disable the strict safety rules injection for the agentic loop."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE projects SET strict_rules=$1, updated_at=now() WHERE id=$2 "
            "RETURNING id, name, bot_type, agentic_model, per_customer_hourly_limit, strict_rules",
            body.strict_rules, project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    return ProjectOut(
        id=row["id"], name=row["name"], bot_type=row["bot_type"],
        agentic_model=row["agentic_model"] or "gpt-4o",
        per_customer_hourly_limit=int(row["per_customer_hourly_limit"] or 30),
        strict_rules=bool(row["strict_rules"] if row["strict_rules"] is not None else True),
    )


@router.delete("/{project_id}", status_code=204, response_class=Response)
async def delete_project(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> Response:
    """D1: Delete a project and all its documents/sessions (CASCADE)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "delete_project")
    # Prevent deleting the last project
    async with pool.acquire() as conn:
        count_row = await conn.fetchrow(
            "SELECT count(*) AS n FROM projects WHERE user_id=$1", current_user.user_id
        )
        if count_row and int(count_row["n"]) <= 1:
            raise HTTPException(400, detail="Cannot delete the last project.")
        result = await conn.execute(
            "DELETE FROM projects WHERE id=$1 AND user_id=$2", project_id, current_user.user_id
        )
    if int(result.split()[-1]) == 0:
        raise HTTPException(404, detail="Project not found")
    return Response(status_code=204)


@router.get("/{project_id}/widget-config", response_model=WidgetConfigOut)
async def get_widget_config(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> WidgetConfigOut:
    """Phase 5: get widget customization for a project (dashboard)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT widget_config FROM projects WHERE id = $1",
            project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    return _widget_from_row(row)


@router.put("/{project_id}/widget-config", response_model=WidgetConfigOut)
async def put_widget_config(
    project_id: UUID,
    body: WidgetConfigIn,
    current_user: TokenData = Depends(get_current_user),
) -> WidgetConfigOut:
    """Phase 5: save widget customization (bot name, avatar, color, welcome message)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")
    cfg = {
        "bot_name": body.bot_name,
        "avatar_url": body.avatar_url,
        "theme_color": body.theme_color,
        "welcome_message": body.welcome_message,
        "icon_style": body.icon_style,
        "icon_glow": body.icon_glow,
        "chat_theme": body.chat_theme,
        "button_shape": body.button_shape,
        "button_size": body.button_size,
        "user_msg_color": body.user_msg_color,
        "bot_msg_color": body.bot_msg_color,
        "bg_color": body.bg_color,
        "text_color": body.text_color,
        "custom_css": _sanitize_custom_css(body.custom_css),
    }
    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE projects
            SET widget_config = COALESCE(widget_config, '{}')::jsonb || $1::jsonb,
                updated_at = now()
            WHERE id = $2
            """,
            json.dumps(cfg), project_id,
        )
        row = await conn.fetchrow(
            "SELECT widget_config FROM projects WHERE id = $1",
            project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    # Invalidate public widget config and query caches for this project
    await widget_config_cache.adelete(str(project_id))
    await query_cache.adelete_prefix("q:")
    return _widget_from_row(row)


# ---------- Phase 6: Chatbot config (greeting, fallback, personality, language) ----------

class ChatbotConfigOut(BaseModel):
    """Chatbot behavior: messages, personality, tone, intelligence, language."""
    greeting: str = "Hi! How can I help you today?"
    fallback_answer: str = "I don't have enough information to answer that. Please try rephrasing or ask something covered in the uploaded documents."
    personality: str = "friendly"
    language: str = "en"
    response_length: str = "medium"
    use_emojis: bool = False
    strict_mode: bool = False
    custom_instructions: str = ""
    topics_to_avoid: str = ""
    role: str = "customer_support"
    custom_role_name: str = ""
    role_description: str = ""
    enable_actions: bool = False
    pii_mode: str = "off"
    moderation_level: str = "off"


class ChatbotConfigIn(BaseModel):
    greeting: str = Field(default="Hi! How can I help you today?", max_length=500)
    fallback_answer: str = Field(default="", max_length=1000)
    personality: str = Field(default="friendly", max_length=64)
    language: str = Field(default="en", max_length=16)
    response_length: str = Field(default="medium", max_length=16)
    use_emojis: bool = Field(default=False)
    strict_mode: bool = Field(default=False)
    custom_instructions: str = Field(default="", max_length=2000)
    topics_to_avoid: str = Field(default="", max_length=1000)
    role: str = Field(default="customer_support", max_length=64)
    custom_role_name: str = Field(default="", max_length=100)
    role_description: str = Field(default="", max_length=2000)
    enable_actions: bool = Field(default=False)
    pii_mode: str = Field(default="off", max_length=16)
    moderation_level: str = Field(default="off", max_length=16)


_DEFAULT_FALLBACK = "I don't have enough information to answer that. Please try rephrasing or ask something covered in the uploaded documents."


def _chatbot_from_row(row) -> ChatbotConfigOut:
    raw = row.get("chatbot_config")
    cfg = json.loads(raw) if isinstance(raw, str) else (raw or {})
    return ChatbotConfigOut(
        greeting=cfg.get("greeting", "Hi! How can I help you today?"),
        fallback_answer=cfg.get("fallback_answer") or _DEFAULT_FALLBACK,
        personality=cfg.get("personality", "friendly"),
        language=cfg.get("language", "en"),
        response_length=cfg.get("response_length", "medium"),
        use_emojis=bool(cfg.get("use_emojis", False)),
        strict_mode=bool(cfg.get("strict_mode", False)),
        custom_instructions=cfg.get("custom_instructions", ""),
        topics_to_avoid=cfg.get("topics_to_avoid", ""),
        role=cfg.get("role", "customer_support"),
        custom_role_name=cfg.get("custom_role_name", ""),
        role_description=cfg.get("role_description", ""),
        enable_actions=bool(cfg.get("enable_actions", False)),
        pii_mode=cfg.get("pii_mode", "off"),
        moderation_level=cfg.get("moderation_level", "off"),
    )


@router.get("/{project_id}/chatbot-config", response_model=ChatbotConfigOut)
async def get_chatbot_config(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> ChatbotConfigOut:
    """Phase 6: get chatbot behavior (greeting, fallback, personality, language)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT chatbot_config FROM projects WHERE id = $1",
            project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    return _chatbot_from_row(row)


class EmbedStatusOut(BaseModel):
    activated: bool


@router.get("/{project_id}/embed-status", response_model=EmbedStatusOut)
async def get_embed_status(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> EmbedStatusOut:
    """Returns whether the embed snippet has been used (any chat session exists for the project)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "view_analytics")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT widget_config FROM projects WHERE id = $1",
            project_id,
        )
        if not row:
            raise HTTPException(404, detail="Project not found")

        raw = row["widget_config"]
        cfg = json.loads(raw) if isinstance(raw, str) else (raw or {})

        # Already flagged in DB — fast path
        if cfg.get("embed_activated"):
            return EmbedStatusOut(activated=True)

        # Check if any chat session exists for this project — most reliable signal
        session_row = await conn.fetchrow(
            "SELECT 1 FROM chat_sessions WHERE project_id = $1 LIMIT 1",
            project_id,
        )
        activated = session_row is not None

        if activated:
            # Persist the flag so future calls hit the fast path
            await conn.execute(
                "UPDATE projects SET widget_config = "
                "COALESCE(widget_config, '{}')::jsonb || '{\"embed_activated\": true}'::jsonb "
                "WHERE id = $1",
                project_id,
            )
            await widget_config_cache.adelete(str(project_id))

        return EmbedStatusOut(activated=activated)


@router.put("/{project_id}/chatbot-config", response_model=ChatbotConfigOut)
async def put_chatbot_config(
    project_id: UUID,
    body: ChatbotConfigIn,
    current_user: TokenData = Depends(get_current_user),
) -> ChatbotConfigOut:
    """Phase 6: save chatbot behavior (influences RAG prompts)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")
    cfg = {
        "greeting": body.greeting,
        "fallback_answer": body.fallback_answer or _DEFAULT_FALLBACK,
        "personality": body.personality,
        "language": body.language,
        "response_length": body.response_length,
        "use_emojis": body.use_emojis,
        "strict_mode": body.strict_mode,
        "custom_instructions": body.custom_instructions,
        "topics_to_avoid": body.topics_to_avoid,
        "role": body.role,
        "custom_role_name": body.custom_role_name,
        "role_description": body.role_description,
        "enable_actions": body.enable_actions,
        "pii_mode": body.pii_mode,
        "moderation_level": body.moderation_level,
    }
    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE projects SET chatbot_config = $1::jsonb, updated_at = now()
            WHERE id = $2
            """,
            json.dumps(cfg), project_id,
        )
        row = await conn.fetchrow(
            "SELECT chatbot_config FROM projects WHERE id = $1",
            project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    return _chatbot_from_row(row)
