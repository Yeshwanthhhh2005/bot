"""
Telegram Bot integration routes.

POST   /api/integrations/telegram/configure?project_id=  — store bot token + set webhook
GET    /api/integrations/telegram/status?project_id=     — connection info
DELETE /api/integrations/telegram/disconnect?project_id= — remove webhook + credentials
POST   /api/integrations/telegram/webhook/{project_id}   — receive updates from Telegram (NO auth)
"""
from __future__ import annotations

import json
import logging
from typing import Optional
from uuid import UUID

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from server.auth import get_current_user, TokenData
from server.database import get_pool
from server.permissions import check_project_permission

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/integrations/telegram", tags=["Telegram"])

TELEGRAM_API = "https://api.telegram.org/bot{token}/{method}"


def _tg_url(token: str, method: str) -> str:
    return f"https://api.telegram.org/bot{token}/{method}"


def _auth(token: TokenData = Depends(get_current_user)) -> TokenData:
    return token


async def _resolve_project(pool, user_id: UUID, project_id: Optional[str]) -> UUID:
    if project_id:
        pid = UUID(project_id)
        await check_project_permission(pool, user_id, pid, "manage_config")
        return pid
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


class TelegramConfig(BaseModel):
    bot_token: str


@router.post("/configure", response_model=dict)
async def configure_telegram(
    body: TelegramConfig,
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """Store Telegram bot token and register webhook with Telegram."""
    pid = await _resolve_project(pool, current_user.user_id, project_id)

    token = body.bot_token.strip()
    if not token:
        raise HTTPException(400, detail="bot_token is required")

    # Validate token by calling getMe
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(_tg_url(token, "getMe"))
    if r.status_code != 200 or not r.json().get("ok"):
        raise HTTPException(400, detail=f"Invalid Telegram bot token: {r.text[:200]}")

    bot_info = r.json()["result"]
    bot_username = bot_info.get("username", "")

    # Register webhook
    from server.config import get_settings
    s = get_settings()
    base_url = (getattr(s, "base_url", "") or "").rstrip("/")
    if not base_url:
        # Try to use public_base_url if defined
        base_url = (getattr(s, "public_base_url", "") or "").rstrip("/")

    webhook_url = f"{base_url}/api/integrations/telegram/webhook/{pid}" if base_url else ""

    webhook_set = False
    if webhook_url:
        async with httpx.AsyncClient(timeout=10.0) as client:
            wr = await client.post(
                _tg_url(token, "setWebhook"),
                json={"url": webhook_url, "allowed_updates": ["message", "callback_query"]},
            )
        webhook_set = wr.status_code == 200 and wr.json().get("ok", False)
        if not webhook_set:
            logger.warning("Telegram setWebhook failed: %s", wr.text[:300])

    config = {"bot_token": token, "bot_username": bot_username, "webhook_url": webhook_url}

    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO channel_connections (project_id, channel, config, status)
               VALUES ($1, 'telegram', $2::jsonb, 'active')
               ON CONFLICT (project_id, channel)
               DO UPDATE SET config = EXCLUDED.config, status = 'active', updated_at = now()""",
            pid, json.dumps(config),
        )

    return {
        "connected": True,
        "bot_username": bot_username,
        "webhook_url": webhook_url,
        "webhook_registered": webhook_set,
        "note": (
            "Webhook registered automatically."
            if webhook_set
            else "Set BASE_URL in your .env to auto-register the webhook, or set it manually in BotFather → Bot Settings."
        ),
    }


@router.get("/status", response_model=dict)
async def telegram_status(
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    pid = await _resolve_project(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT config, status, created_at FROM channel_connections
               WHERE project_id = $1 AND channel = 'telegram'""",
            pid,
        )

    if not row or row["status"] == "disconnected":
        return {"connected": False}

    cfg = json.loads(row["config"]) if isinstance(row["config"], str) else (row["config"] or {})
    return {
        "connected": True,
        "bot_username": cfg.get("bot_username", ""),
        "webhook_url": cfg.get("webhook_url", ""),
        "status": row["status"],
        "connected_at": row["created_at"].isoformat() if row["created_at"] else None,
    }


@router.delete("/disconnect", response_model=dict)
async def disconnect_telegram(
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    pid = await _resolve_project(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT config FROM channel_connections
               WHERE project_id = $1 AND channel = 'telegram' AND status = 'active'""",
            pid,
        )

    if row:
        cfg = json.loads(row["config"]) if isinstance(row["config"], str) else (row["config"] or {})
        token = cfg.get("bot_token", "")
        if token:
            try:
                async with httpx.AsyncClient(timeout=8.0) as client:
                    await client.post(_tg_url(token, "deleteWebhook"))
            except Exception:
                pass

    async with pool.acquire() as conn:
        await conn.execute(
            """UPDATE channel_connections
               SET status = 'disconnected', config = '{}', updated_at = now()
               WHERE project_id = $1 AND channel = 'telegram'""",
            pid,
        )

    return {"connected": False}


@router.post("/webhook/{project_id}", include_in_schema=False)
async def telegram_webhook(
    project_id: UUID,
    request: Request,
    background_tasks: BackgroundTasks,
    pool=Depends(get_pool),
):
    """
    Receive Telegram updates. No auth — Telegram calls this endpoint.
    Return 200 immediately; process in background.
    """
    try:
        update = await request.json()
    except Exception:
        return {"ok": True}

    # Load credentials
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT config FROM channel_connections
               WHERE project_id = $1 AND channel = 'telegram' AND status = 'active'""",
            project_id,
        )

    if not row:
        return {"ok": True}

    cfg = json.loads(row["config"]) if isinstance(row["config"], str) else (row["config"] or {})
    token = cfg.get("bot_token", "")
    if not token:
        return {"ok": True}

    background_tasks.add_task(_handle_telegram_update, pool, project_id, token, update)
    return {"ok": True}


async def _handle_telegram_update(pool, project_id: UUID, token: str, update: dict):
    """Background: process Telegram message and reply."""
    from server.channels.pipeline import get_or_create_channel_session, process_query

    try:
        message = update.get("message") or update.get("edited_message")
        if not message:
            return

        text = (message.get("text") or "").strip()
        if not text:
            return

        # Ignore bot commands other than /start
        if text.startswith("/") and not text.startswith("/start"):
            return

        if text.startswith("/start"):
            text = "Hello"

        chat = message.get("chat", {})
        chat_id = str(chat.get("id", ""))
        from_user = message.get("from", {})
        user_id_tg = str(from_user.get("id", chat_id))
        first_name = from_user.get("first_name", "")
        last_name = from_user.get("last_name", "")
        user_name = f"{first_name} {last_name}".strip() or from_user.get("username", "")

        if not chat_id:
            return

        session_id = await get_or_create_channel_session(
            pool, project_id, "telegram", chat_id, user_id_tg
        )

        result = await process_query(
            pool,
            project_id,
            text,
            session_id=session_id,
            channel="telegram",
            channel_user_id=user_id_tg,
            user_name=user_name,
        )

        answer = result.get("answer", "Sorry, I could not process your request.")

        # Send reply via Telegram sendMessage
        payload = {
            "chat_id": chat_id,
            "text": answer,
            "parse_mode": "HTML",
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(_tg_url(token, "sendMessage"), json=payload)
        if resp.status_code != 200:
            logger.warning(
                "_handle_telegram_update: sendMessage failed for chat %s: %s",
                chat_id, resp.text[:200],
            )

    except Exception:
        logger.exception("_handle_telegram_update: error for project %s", project_id)
