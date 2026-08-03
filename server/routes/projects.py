"""
Projects API: list and manage projects (Phase 1). Phase 5: widget config. Phase 6: chatbot config.
"""
from __future__ import annotations

import json
import re
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator

from server.audit import log_audit
from server.auth import TokenData, get_current_user
from server.cache import query_cache, widget_config_cache
from server.css_sanitizer import sanitize_css as _sanitize_custom_css
from server.database import get_pool
from server.permissions import check_project_permission
from server.usage import check_agentic_allowed, check_feature_access, check_project_limit, get_plan_for_user

# Bug 3 fix: tight color validator. Empty string = "use the theme's default";
# otherwise must be a 3/4/6/8-digit hex (#abc, #abcd, #aabbcc, #aabbccdd).
_HEX_COLOR_RE = re.compile(r"^(?:|#[0-9A-Fa-f]{3,8})$")

# Bug 4 fix: avatar must be empty / data:image/* / https:// — anything else is rejected.
_AVATAR_URL_RE = re.compile(r"^(?:|https://[^\s]+|data:image/(?:png|jpeg|jpg|gif|webp|svg\+xml);base64,[A-Za-z0-9+/=]+)$")

# Bug 5 fix: cap base64 avatars at 100 KB. A 64×64 JPEG at quality 85 is well under
# 5 KB, so this still leaves a 20× headroom while preventing JSONB bloat.
_MAX_AVATAR_LEN = 100_000

# Bug 7 fix: only the supported tokens for these enums are accepted.
# MUST stay in sync with client/src/lib/chat-themes.ts (CHAT_THEMES + MORE_THEMES).
# When these drifted, every "More Themes" (premium) id was rejected by the
# chat_theme validator with a 422, which the dashboard couldn't render — so
# selecting a premium theme and saving crashed the Customization page.
ALLOWED_THEMES = {
    # Base themes (client CHAT_THEMES)
    "default", "dark", "ocean", "sunset", "forest", "rose", "midnight",
    "purple", "teal", "amber", "slate", "neon", "sakura", "coffee",
    # Premium themes (client MORE_THEMES) — professional / corporate
    "corporate-navy", "graphite", "royal-blue", "emerald-pro", "burgundy",
    "steel-blue", "charcoal-gold", "oxford",
    # dark / moody
    "obsidian", "carbon", "dracula", "nord", "deep-sea", "wine-noir",
    "emerald-night", "plum-noir", "midnight-blue", "onyx-rose",
    # cyan / teal
    "cyan-pop", "lagoon", "seafoam", "sky-blue", "aqua-mint",
    # green / nature
    "sage", "moss", "mint-fresh", "olive", "fern", "jungle",
    # warm / amber
    "honey", "citrus", "butter", "caramel", "clay", "cocoa",
    # orange / red
    "tangerine", "cherry", "crimson", "coral",
    # pink / magenta
    "bubblegum", "blush", "magenta", "flamingo", "fuchsia",
    # purple / violet
    "lavender", "violet-pop", "indigo", "grape",
    # pastel / soft
    "peach-soft", "periwinkle",
}
ALLOWED_ICON_STYLES = {
    "message", "bot", "sparkle", "zap", "heart", "star", "help", "square",
    "smile", "headphones", "shield", "rocket", "phone", "lightbulb", "brain",
    "custom",
}
ALLOWED_BUTTON_SHAPES = {
    "circle", "rounded", "square", "triangle", "blob", "drop", "notch", "icon",
}
ALLOWED_BUTTON_SIZES = {"sm", "md", "lg", "xl"}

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
    # New: typing-area panel background (overrides theme's inputBg)
    input_bg_color: str = ""
    # New: secondary UI color — timestamps, copy button, footer, feedback icons
    ui_accent_color: str = ""
    custom_css: Optional[str] = None


class WidgetConfigIn(BaseModel):
    bot_name: str = Field(default="Assistant", max_length=64)
    # Bug 4 + Bug 5: scheme allowlist + cap on base64 length
    avatar_url: str = Field(default="", max_length=_MAX_AVATAR_LEN)
    # Bug 3: each color must be empty or a hex
    theme_color: str = Field(default="#6366f1", max_length=32)
    welcome_message: str = Field(default="Hi! How can I help you today?", max_length=500)
    # Bug 7: enum allowlists
    icon_style: str = Field(default="message", max_length=32)
    icon_glow: bool = Field(default=False)
    chat_theme: str = Field(default="default", max_length=32)
    button_shape: str = Field(default="circle", max_length=32)
    button_size: Literal["sm", "md", "lg", "xl"] = "md"
    user_msg_color: str = Field(default="", max_length=32)
    bot_msg_color: str = Field(default="", max_length=32)
    bg_color: str = Field(default="", max_length=32)
    text_color: str = Field(default="", max_length=32)
    # Typing panel background (input row at the bottom of the chatbot)
    input_bg_color: str = Field(default="", max_length=32)
    # Secondary UI elements color (timestamps, copy button, footer text, feedback icons)
    ui_accent_color: str = Field(default="", max_length=32)
    custom_css: Optional[str] = Field(default=None, max_length=50000)

    @field_validator(
        "theme_color", "user_msg_color", "bot_msg_color", "bg_color", "text_color",
        "input_bg_color", "ui_accent_color",
    )
    @classmethod
    def _valid_hex(cls, v: str) -> str:
        if not _HEX_COLOR_RE.match(v or ""):
            raise ValueError("must be empty or a hex color like #6366f1")
        return v

    @field_validator("avatar_url")
    @classmethod
    def _valid_avatar(cls, v: str) -> str:
        if not _AVATAR_URL_RE.match(v or ""):
            raise ValueError("avatar_url must be empty, an https:// URL, or a data:image/* base64 URL")
        return v

    @field_validator("chat_theme")
    @classmethod
    def _valid_theme(cls, v: str) -> str:
        if v and v not in ALLOWED_THEMES:
            raise ValueError(f"chat_theme must be one of: {', '.join(sorted(ALLOWED_THEMES))}")
        return v or "default"

    @field_validator("icon_style")
    @classmethod
    def _valid_icon(cls, v: str) -> str:
        if v and v not in ALLOWED_ICON_STYLES:
            raise ValueError(f"icon_style must be one of: {', '.join(sorted(ALLOWED_ICON_STYLES))}")
        return v or "message"

    @field_validator("button_shape")
    @classmethod
    def _valid_shape(cls, v: str) -> str:
        if v and v not in ALLOWED_BUTTON_SHAPES:
            raise ValueError(f"button_shape must be one of: {', '.join(sorted(ALLOWED_BUTTON_SHAPES))}")
        return v or "circle"


_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _safe_color(value: object, default: str = "") -> str:
    """Return value only if it is a valid hex color string, else default."""
    v = (value or "").strip() if isinstance(value, str) else ""
    return v if _HEX_COLOR_RE.match(v) else default


def _safe_str(value: object, default: str, max_len: int) -> str:
    """Strip HTML tags, cap at max_len, fall back to default if empty."""
    v = _HTML_TAG_RE.sub("", str(value)).strip() if value is not None else ""
    return (v or default)[:max_len]


def _widget_from_row(row) -> WidgetConfigOut:
    raw = row["widget_config"]
    cfg = json.loads(raw) if isinstance(raw, str) else (raw or {})

    # Sanitize every field as it comes out of storage so stale/injected data
    # never reaches the frontend. Invalid colors fall back to their defaults;
    # text fields are capped and stripped.
    bot_name = _safe_str(cfg.get("bot_name"), "Assistant", 64) or "Assistant"
    avatar_url = cfg.get("avatar_url", "") or ""
    if not isinstance(avatar_url, str) or not _AVATAR_URL_RE.match(avatar_url):
        avatar_url = ""

    icon_style = cfg.get("icon_style", "message")
    if icon_style not in ALLOWED_ICON_STYLES:
        icon_style = "message"

    chat_theme = cfg.get("chat_theme", "default")
    if chat_theme not in ALLOWED_THEMES:
        chat_theme = "default"

    button_shape = cfg.get("button_shape", "circle")
    if button_shape not in ALLOWED_BUTTON_SHAPES:
        button_shape = "circle"

    button_size = cfg.get("button_size", "md")
    if button_size not in ("sm", "md", "lg", "xl"):
        button_size = "md"

    return WidgetConfigOut(
        bot_name=bot_name,
        avatar_url=avatar_url,
        theme_color=_safe_color(cfg.get("theme_color"), "#6366f1"),
        welcome_message=_safe_str(cfg.get("welcome_message"), "Hi! How can I help you today?", 500),
        icon_style=icon_style,
        icon_glow=bool(cfg.get("icon_glow", False)),
        chat_theme=chat_theme,
        button_shape=button_shape,
        button_size=button_size,
        user_msg_color=_safe_color(cfg.get("user_msg_color"), ""),
        bot_msg_color=_safe_color(cfg.get("bot_msg_color"), ""),
        bg_color=_safe_color(cfg.get("bg_color"), ""),
        text_color=_safe_color(cfg.get("text_color"), ""),
        input_bg_color=_safe_color(cfg.get("input_bg_color"), ""),
        ui_accent_color=_safe_color(cfg.get("ui_accent_color"), ""),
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


_LIMITED_THEMES = {"default", "dark", "ocean"}


@router.put("/{project_id}/widget-config", response_model=WidgetConfigOut)
async def put_widget_config(
    project_id: UUID,
    body: WidgetConfigIn,
    current_user: TokenData = Depends(get_current_user),
) -> WidgetConfigOut:
    """Phase 5: save widget customization (bot name, avatar, color, welcome message).

    Bug 1 fix: server enforces plan-based theme gating. The dashboard now also
    shows PRO badges, but a hostile/curl-driven request would still bypass UI
    gating without this check.
    Bug 2 fix: custom_css requires `allow_custom_css` on the plan; otherwise the
    field is silently dropped (and an explicit value triggers 403).
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    # MOCK_BILLING bypass mirrors api_keys/webhooks/custom_actions for dev.
    import os as _os
    _mock_billing = _os.getenv("MOCK_BILLING", "false").lower() in ("1", "true", "yes")
    if _mock_billing:
        themes_avail, allow_css = "all", True
    else:
        plan = await get_plan_for_user(pool, current_user.user_id)
        themes_avail = (plan.get("themes_available") or "limited") if plan else "limited"
        allow_css = bool(plan.get("allow_custom_css", False)) if plan else False

    # Bug 1: free users picking a paid theme → 402 with a helpful error
    if themes_avail == "limited" and body.chat_theme not in _LIMITED_THEMES:
        raise HTTPException(
            402,
            detail=(
                f"The '{body.chat_theme}' theme requires a paid plan. "
                "Free plan supports: " + ", ".join(sorted(_LIMITED_THEMES))
            ),
        )

    # Bug 2: custom_css requires Enterprise (or any plan with allow_custom_css)
    if body.custom_css and not allow_css:
        raise HTTPException(
            402,
            detail="Custom CSS requires the Enterprise plan. Upgrade to use this feature.",
        )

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
        "input_bg_color": body.input_bg_color,
        "ui_accent_color": body.ui_accent_color,
        # Sanitize CSS even when present, then drop if plan doesn't allow.
        "custom_css": _sanitize_custom_css(body.custom_css) if allow_css else "",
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

    # Bug 9: scope query-cache invalidation to this project. The previous
    # `q:` prefix flushed every project's cached RAG answers on any color tweak.
    await widget_config_cache.adelete(str(project_id))
    await query_cache.adelete_prefix(f"q:{project_id}:")

    # Bug 8: audit-log every customization change so a defaced widget is traceable.
    import asyncio as _asyncio_w
    _asyncio_w.create_task(log_audit(
        pool,
        user_id=current_user.user_id,
        project_id=project_id,
        action="widget_config.updated",
        resource_type="project",
        resource_id=str(project_id),
        details={
            "chat_theme": body.chat_theme,
            "icon_style": body.icon_style,
            "button_shape": body.button_shape,
            "bot_name_changed": True,
            "has_custom_css": bool(cfg["custom_css"]),
        },
    ))

    # Dashboard notification — customization changes saved.
    try:
        from server.notifications import create_notification
        await create_notification(
            pool,
            user_id=current_user.user_id,
            project_id=project_id,
            category="customization",
            severity="success",
            title="Customization saved",
            description=(
                f"Theme set to '{body.chat_theme}'. Bot name, colors and "
                f"layout have been updated for your widget."
            ),
            link="/app/customization",
            metadata={"chat_theme": body.chat_theme, "icon_style": body.icon_style},
            dedupe_key=f"customization:saved:{project_id}",
        )
    except Exception:
        import logging as _l
        _l.getLogger(__name__).exception("widget_config notification failed")
    return _widget_from_row(row)


class WidgetBasicsIn(BaseModel):
    """Narrow model for the Embed Widget page — only the 4 fields it owns."""
    bot_name: str = Field(default="Assistant", max_length=64)
    avatar_url: str = Field(default="")
    theme_color: str = Field(default="#6366f1", max_length=32)
    welcome_message: str = Field(default="Hi! How can I help you today?", max_length=500)

    @field_validator("theme_color")
    @classmethod
    def _valid_color(cls, v: str) -> str:
        if not _HEX_COLOR_RE.match(v or ""):
            raise ValueError("must be empty or a hex color like #6366f1")
        return v

    @field_validator("avatar_url")
    @classmethod
    def _valid_avatar(cls, v: str) -> str:
        if not _AVATAR_URL_RE.match(v or ""):
            raise ValueError("avatar_url must be empty, an https:// URL, or a data:image/* base64 URL")
        return v


@router.patch("/{project_id}/widget-basics", response_model=WidgetConfigOut)
async def patch_widget_basics(
    project_id: UUID,
    body: WidgetBasicsIn,
    current_user: TokenData = Depends(get_current_user),
) -> WidgetConfigOut:
    """Patch only the 4 fields managed by the Embed Widget page.

    Unlike the full PUT, this never touches plan-gated fields (chat_theme,
    custom_css, icon_style, etc.) so it cannot trigger plan-upgrade errors
    regardless of what the Customization page has set.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    patch = json.dumps({
        "bot_name": body.bot_name,
        "avatar_url": body.avatar_url,
        "theme_color": body.theme_color,
        "welcome_message": body.welcome_message,
    })
    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE projects
            SET widget_config = COALESCE(widget_config, '{}'::jsonb) || $1::jsonb,
                updated_at = now()
            WHERE id = $2
            """,
            patch, project_id,
        )
        row = await conn.fetchrow(
            "SELECT widget_config FROM projects WHERE id = $1", project_id
        )
    if not row:
        raise HTTPException(404, detail="Project not found")

    await widget_config_cache.adelete(str(project_id))

    # Dashboard notification — widget settings saved.
    try:
        from server.notifications import create_notification
        await create_notification(
            pool,
            user_id=current_user.user_id,
            project_id=project_id,
            category="widget",
            severity="success",
            title="Widget settings saved",
            description="Your embed widget configuration has been updated.",
            link="/app/widget",
            dedupe_key=f"widget:saved:{project_id}",
        )
    except Exception:
        import logging as _l
        _l.getLogger(__name__).exception("widget-basics notification failed")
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


# Allowlists for enum-shaped chatbot fields. These values flow straight into
# the system prompt via f-strings, so an unknown string would be a prompt-
# injection vector. The `role` list mirrors the Embed page UI exactly — keep
# them in sync.
class ChatbotConfigIn(BaseModel):
    greeting: str = Field(default="Hi! How can I help you today?", max_length=500)
    fallback_answer: str = Field(default="", max_length=1000)
    personality: Literal["friendly", "formal", "concise", "supportive"] = "friendly"
    language: str = Field(default="en", max_length=16)
    response_length: Literal["short", "medium", "detailed"] = "medium"
    use_emojis: bool = Field(default=False)
    strict_mode: bool = Field(default=False)
    custom_instructions: str = Field(default="", max_length=2000)
    topics_to_avoid: str = Field(default="", max_length=1000)
    role: Literal[
        "customer_support", "sales_assistant", "knowledge_base", "hr_assistant",
        "tech_support", "ask_ai", "health_wellness", "business_advisor",
        "tutor", "custom",
    ] = "customer_support"
    custom_role_name: str = Field(default="", max_length=100)
    role_description: str = Field(default="", max_length=2000)
    enable_actions: bool = Field(default=False)
    pii_mode: Literal["off", "detect", "mask", "block"] = "off"
    moderation_level: Literal["off", "lenient", "standard", "strict"] = "off"

    @field_validator("language")
    @classmethod
    def _valid_language(cls, v: str) -> str:
        # Lazily import to avoid circulars; the canonical names live alongside
        # the widget's translation prompt.
        from server.routes.widget_public import _LANG_NAMES
        v = (v or "en").strip().lower()
        if v and v not in _LANG_NAMES:
            raise ValueError(
                f"language must be a known ISO code (e.g. en, es, fr, hi, zh). Got: {v!r}"
            )
        return v or "en"


_DEFAULT_FALLBACK = "I don't have enough information to answer that. Please try rephrasing or ask something covered in the uploaded documents."


def _chatbot_from_row(row) -> ChatbotConfigOut:
    raw = row.get("chatbot_config")
    cfg = json.loads(raw) if isinstance(raw, str) else (raw or {})

    _VALID_PERSONALITY = {"friendly", "formal", "concise", "supportive"}
    _VALID_LENGTH = {"short", "medium", "detailed"}
    _VALID_PII = {"off", "detect", "mask", "block"}
    _VALID_MOD = {"off", "lenient", "standard", "strict"}
    _VALID_ROLES = {
        "customer_support", "sales_assistant", "knowledge_base", "hr_assistant",
        "tech_support", "ask_ai", "health_wellness", "business_advisor", "tutor", "custom",
    }

    personality = cfg.get("personality", "friendly")
    if personality not in _VALID_PERSONALITY:
        personality = "friendly"

    response_length = cfg.get("response_length", "medium")
    if response_length not in _VALID_LENGTH:
        response_length = "medium"

    pii_mode = cfg.get("pii_mode", "off")
    if pii_mode not in _VALID_PII:
        pii_mode = "off"

    moderation_level = cfg.get("moderation_level", "off")
    if moderation_level not in _VALID_MOD:
        moderation_level = "off"

    role = cfg.get("role", "customer_support")
    if role not in _VALID_ROLES:
        role = "customer_support"

    return ChatbotConfigOut(
        greeting=_safe_str(cfg.get("greeting"), "Hi! How can I help you today?", 500),
        fallback_answer=_safe_str(cfg.get("fallback_answer"), _DEFAULT_FALLBACK, 1000) or _DEFAULT_FALLBACK,
        personality=personality,
        language=cfg.get("language", "en"),
        response_length=response_length,
        use_emojis=bool(cfg.get("use_emojis", False)),
        strict_mode=bool(cfg.get("strict_mode", False)),
        custom_instructions=_safe_str(cfg.get("custom_instructions"), "", 2000),
        topics_to_avoid=_safe_str(cfg.get("topics_to_avoid"), "", 1000),
        role=role,
        custom_role_name=_safe_str(cfg.get("custom_role_name"), "", 100),
        role_description=_safe_str(cfg.get("role_description"), "", 2000),
        enable_actions=bool(cfg.get("enable_actions", False)),
        pii_mode=pii_mode,
        moderation_level=moderation_level,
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

        # "Active on the web" must mean the widget actually loaded / queried from
        # a REAL external origin. That is recorded as widget_config.embed_activated
        # by the origin-gated setters in widget_public.py (config fetch + widget
        # query, which both require the request origin to be external).
        #
        # We deliberately DO NOT infer activation from the mere existence of a
        # chat_session: the in-dashboard chatbot preview/test also creates sessions
        # (same origin), which previously flipped brand-new, never-embedded
        # accounts to "Active on the web".
        return EmbedStatusOut(activated=bool(cfg.get("embed_activated")))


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
        # Bug 2 fix: merge into existing chatbot_config instead of replacing.
        # The previous full-replace SQL silently nuked any keys the caller
        # didn't include (e.g. role/custom_role_name from the Embed page).
        await conn.execute(
            """
            UPDATE projects
            SET chatbot_config = COALESCE(chatbot_config, '{}'::jsonb) || $1::jsonb,
                updated_at = now()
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

    # Bug 5 fix: audit-log every behavior change so PII / moderation / strict_mode
    # toggles are traceable. Fire-and-forget — failure is logged, never raised.
    import asyncio as _asyncio_b
    _asyncio_b.create_task(log_audit(
        pool,
        user_id=current_user.user_id,
        project_id=project_id,
        action="chatbot_config.updated",
        resource_type="project",
        resource_id=str(project_id),
        details={
            "personality": body.personality,
            "language": body.language,
            "response_length": body.response_length,
            "strict_mode": body.strict_mode,
            "use_emojis": body.use_emojis,
            "enable_actions": body.enable_actions,
            "pii_mode": body.pii_mode,
            "moderation_level": body.moderation_level,
            "role": body.role,
            "custom_instructions_len": len(body.custom_instructions or ""),
            "topics_to_avoid_len": len(body.topics_to_avoid or ""),
        },
    ))

    # Bug 9 fix: invalidate cached widget config + project's RAG cache so the
    # next message picks up the new behavior immediately.
    await widget_config_cache.adelete(str(project_id))
    await query_cache.adelete_prefix(f"q:{project_id}:")

    return _chatbot_from_row(row)


# ── Embed allowlist (Bug 4 fix) ────────────────────────────────────────────
# Lets the project owner restrict which domains the widget snippet will work
# from. Empty list = allow everywhere (back-compat).

class AllowedOriginsOut(BaseModel):
    allowed_origins: list[str]


class AllowedOriginsIn(BaseModel):
    allowed_origins: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("allowed_origins")
    @classmethod
    def _normalize(cls, v: list[str]) -> list[str]:
        cleaned: list[str] = []
        for raw in v or []:
            if not isinstance(raw, str):
                continue
            s = raw.strip().lower()
            # Allow either bare host ("acme.com") or scheme://host[:port]
            if s.startswith("http://") or s.startswith("https://"):
                from urllib.parse import urlparse
                p = urlparse(s)
                s = (p.hostname or "") + (f":{p.port}" if p.port else "")
            # Reject empty + obvious junk
            if not s or " " in s or len(s) > 200:
                raise ValueError(f"Invalid origin: {raw!r}")
            cleaned.append(s)
        # Dedupe, preserve order
        seen: set[str] = set()
        out: list[str] = []
        for s in cleaned:
            if s not in seen:
                seen.add(s); out.append(s)
        return out


@router.get("/{project_id}/allowed-origins", response_model=AllowedOriginsOut)
async def get_allowed_origins(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> AllowedOriginsOut:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT allowed_origins FROM projects WHERE id = $1", project_id
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    return AllowedOriginsOut(allowed_origins=list(row["allowed_origins"] or []))


@router.put("/{project_id}/allowed-origins", response_model=AllowedOriginsOut)
async def put_allowed_origins(
    project_id: UUID,
    body: AllowedOriginsIn,
    current_user: TokenData = Depends(get_current_user),
) -> AllowedOriginsOut:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE projects SET allowed_origins = $1::text[], updated_at = now() WHERE id = $2",
            body.allowed_origins, project_id,
        )
        row = await conn.fetchrow(
            "SELECT allowed_origins FROM projects WHERE id = $1", project_id
        )
    if not row:
        raise HTTPException(404, detail="Project not found")

    # Audit-log the change so a snippet hijacking attempt is traceable.
    import asyncio as _asyncio_o
    _asyncio_o.create_task(log_audit(
        pool,
        user_id=current_user.user_id,
        project_id=project_id,
        action="allowed_origins.updated",
        resource_type="project",
        resource_id=str(project_id),
        details={"count": len(body.allowed_origins), "origins": body.allowed_origins[:20]},
    ))
    await widget_config_cache.adelete(str(project_id))
    return AllowedOriginsOut(allowed_origins=list(row["allowed_origins"] or []))


# ── Handoff settings ─────────────────────────────────────────────────────────
# Per-project toggle + natural-language trigger use-cases. When the toggle is
# off, the chatbot will never initiate a handoff. When on, the trigger list is
# injected into the system prompt and the LLM signals a match via a `[[HANDOFF]]`
# sentinel that widget_public.py intercepts and converts into a `handoff` SSE
# event. The fallback_message is what the bot says when a trigger fires
# (current platform is async-only — there is no live agent presence concept).


class HandoffSettingsIn(BaseModel):
    enabled: bool = False
    # No pydantic-level max_length on triggers — the validator below trims
    # silently to 20 so an honest mis-count from a non-dashboard caller (a
    # curl script or third-party SDK) doesn't become a 422.
    triggers: list[str] = Field(default_factory=list)
    fallback_message: Optional[str] = Field(default=None, max_length=500)

    @field_validator("triggers")
    @classmethod
    def _clean_triggers(cls, v: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for raw in v:
            s = (raw or "").strip()
            if not s:
                continue
            if len(s) > 200:
                s = s[:200]
            key = s.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(s)
            if len(out) >= 20:
                break
        return out

    @field_validator("fallback_message")
    @classmethod
    def _clean_fallback(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        s = v.strip()
        return s or None


class HandoffSettingsOut(BaseModel):
    enabled: bool
    triggers: list[str]
    fallback_message: Optional[str]


@router.get("/{project_id}/handoff-settings", response_model=HandoffSettingsOut)
async def get_handoff_settings(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> HandoffSettingsOut:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT handoff_enabled, handoff_triggers, handoff_fallback_message"
            " FROM projects WHERE id = $1",
            project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    raw_triggers = row["handoff_triggers"]
    if isinstance(raw_triggers, str):
        try:
            raw_triggers = json.loads(raw_triggers)
        except json.JSONDecodeError:
            raw_triggers = []
    triggers = [str(t) for t in (raw_triggers or []) if isinstance(t, (str, int, float))]
    return HandoffSettingsOut(
        enabled=bool(row["handoff_enabled"]),
        triggers=triggers,
        fallback_message=row["handoff_fallback_message"],
    )


@router.put("/{project_id}/handoff-settings", response_model=HandoffSettingsOut)
async def put_handoff_settings(
    project_id: UUID,
    body: HandoffSettingsIn,
    current_user: TokenData = Depends(get_current_user),
) -> HandoffSettingsOut:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")
    # Enabling handoff requires a plan that allows it; disabling is always fine
    # so a user who downgrades isn't locked out of clearing the flag.
    if body.enabled:
        await check_feature_access(pool, current_user.user_id, "handoff")

    async with pool.acquire() as conn:
        await conn.execute(
            """UPDATE projects
               SET handoff_enabled = $1,
                   handoff_triggers = $2::jsonb,
                   handoff_fallback_message = $3,
                   updated_at = now()
               WHERE id = $4""",
            body.enabled,
            json.dumps(body.triggers),
            body.fallback_message,
            project_id,
        )
        row = await conn.fetchrow(
            "SELECT handoff_enabled, handoff_triggers, handoff_fallback_message"
            " FROM projects WHERE id = $1",
            project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    await widget_config_cache.adelete(str(project_id))
    raw_triggers = row["handoff_triggers"]
    if isinstance(raw_triggers, str):
        try:
            raw_triggers = json.loads(raw_triggers)
        except json.JSONDecodeError:
            raw_triggers = []
    triggers = [str(t) for t in (raw_triggers or []) if isinstance(t, (str, int, float))]
    return HandoffSettingsOut(
        enabled=bool(row["handoff_enabled"]),
        triggers=triggers,
        fallback_message=row["handoff_fallback_message"],
    )


# ── Voice agent settings ────────────────────────────────────────────────────
#
# The voice agent is a *delivery layer* on top of the shared RAG brain
# (process_query): answers always come from the project's own knowledge, so
# voice minutes stay inside quota/billing. This endpoint just manages the
# per-project config (voice_config JSONB) the read-aloud widget + dashboard
# use. Available to all plans (metering/caps come later).

# Tones borrowed from the ElevenLabs handoff prototype's prompt templates —
# they shape how spoken answers read.
VOICE_TONES = frozenset({"friendly", "professional", "concise", "empathetic"})
VOICE_PROVIDERS = frozenset({"openai", "elevenlabs"})  # elevenlabs is Phase 2


class VoiceSettingsIn(BaseModel):
    enabled: bool = False
    # Whether the speaker control appears inside the chat widget. When False the
    # voice agent is still usable from its own dashboard/standalone surface but
    # is not embedded in the bubble — the "embed in chatbot" toggle.
    embed_in_widget: bool = True
    provider: str = "openai"
    voice: str = "alloy"
    language: str = "en"
    tone: str = "friendly"
    first_message: str = Field(default="", max_length=500)

    @field_validator("provider")
    @classmethod
    def _clean_provider(cls, v: str) -> str:
        v = (v or "openai").strip().lower()
        return v if v in VOICE_PROVIDERS else "openai"

    @field_validator("voice")
    @classmethod
    def _clean_voice(cls, v: str) -> str:
        from server.voice.tts import OPENAI_VOICES, DEFAULT_VOICE
        v = (v or "").strip()
        # Only OpenAI voices are validated here; ElevenLabs voice ids are opaque
        # strings, so accept any non-empty value (Phase 2).
        return v if v in OPENAI_VOICES else (v or DEFAULT_VOICE)

    @field_validator("tone")
    @classmethod
    def _clean_tone(cls, v: str) -> str:
        v = (v or "friendly").strip().lower()
        return v if v in VOICE_TONES else "friendly"

    @field_validator("language")
    @classmethod
    def _clean_language(cls, v: str) -> str:
        v = (v or "en").strip().lower()[:16]
        return v or "en"


class VoiceSettingsOut(BaseModel):
    enabled: bool
    embed_in_widget: bool
    provider: str
    voice: str
    language: str
    tone: str
    first_message: str


def _voice_out(raw) -> VoiceSettingsOut:
    """Coerce the voice_config JSONB (dict or str) into the response model."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raw = {}
    vc = raw or {}
    return VoiceSettingsOut(
        enabled=bool(vc.get("enabled", False)),
        embed_in_widget=bool(vc.get("embed_in_widget", True)),
        provider=str(vc.get("provider", "openai") or "openai"),
        voice=str(vc.get("voice", "alloy") or "alloy"),
        language=str(vc.get("language", "en") or "en"),
        tone=str(vc.get("tone", "friendly") or "friendly"),
        first_message=str(vc.get("first_message", "") or ""),
    )


@router.get("/{project_id}/voice-settings", response_model=VoiceSettingsOut)
async def get_voice_settings(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> VoiceSettingsOut:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT voice_config FROM projects WHERE id = $1", project_id
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    return _voice_out(row["voice_config"])


@router.put("/{project_id}/voice-settings", response_model=VoiceSettingsOut)
async def put_voice_settings(
    project_id: UUID,
    body: VoiceSettingsIn,
    current_user: TokenData = Depends(get_current_user),
) -> VoiceSettingsOut:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    payload = {
        "enabled": body.enabled,
        "embed_in_widget": body.embed_in_widget,
        "provider": body.provider,
        "voice": body.voice,
        "language": body.language,
        "tone": body.tone,
        "first_message": body.first_message,
    }
    async with pool.acquire() as conn:
        # Merge so any future keys (e.g. an ElevenLabs agent_id) survive a save
        # from the read-aloud UI, which doesn't know about them.
        await conn.execute(
            """UPDATE projects
               SET voice_config = COALESCE(voice_config, '{}'::jsonb) || $1::jsonb,
                   updated_at = now()
               WHERE id = $2""",
            json.dumps(payload),
            project_id,
        )
        row = await conn.fetchrow(
            "SELECT voice_config FROM projects WHERE id = $1", project_id
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    # The widget config payload carries voice_enabled/voice, so bust its cache.
    await widget_config_cache.adelete(str(project_id))
    return _voice_out(row["voice_config"])


class VoicePreviewIn(BaseModel):
    voice: str = "alloy"
    text: str = Field(default="", max_length=300)


@router.post("/{project_id}/voice-preview")
async def voice_preview(
    project_id: UUID,
    body: VoicePreviewIn,
    current_user: TokenData = Depends(get_current_user),
) -> Response:
    """Audition a voice from the dashboard before enabling it.

    Authenticated + permission-scoped (not gated on voice_config.enabled) so an
    operator can hear each voice while deciding. Returns MP3 audio.
    """
    from server.voice.tts import synthesize_openai, TTSError

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    await check_project_permission(pool, current_user.user_id, project_id, "manage_config")

    sample = (body.text or "").strip() or (
        "Hi! I'm your voice assistant. I can answer questions about your "
        "business out loud, using your uploaded knowledge."
    )
    try:
        audio = await synthesize_openai(sample, voice=body.voice)
    except TTSError as e:
        raise HTTPException(502, detail=f"Speech synthesis failed: {e}")
    return Response(
        content=audio,
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store"},
    )
