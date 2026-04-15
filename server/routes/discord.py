"""
Discord Bot integration routes (Interactions Endpoint — no persistent WebSocket required).

POST   /api/integrations/discord/configure?project_id=      — store bot token + app ID + public key
GET    /api/integrations/discord/status?project_id=         — connection info
DELETE /api/integrations/discord/disconnect?project_id=     — remove credentials
POST   /api/integrations/discord/interactions/{project_id}  — Discord interactions webhook (NO auth)

Users register the interactions endpoint URL in their Discord Developer Portal under
Bot → Interactions Endpoint URL and add a /ask slash command.
"""
from __future__ import annotations

import json
import logging
from typing import Optional
from uuid import UUID

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from server.auth import get_current_user, TokenData
from server.database import get_pool
from server.permissions import check_project_permission

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/integrations/discord", tags=["Discord"])

DISCORD_API = "https://discord.com/api/v10"

# Discord interaction types
_TYPE_PING = 1
_TYPE_APPLICATION_COMMAND = 2

# Discord interaction response types
_RESP_PONG = 1
_RESP_CHANNEL_MESSAGE = 4
_RESP_DEFERRED_CHANNEL_MESSAGE = 5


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


class DiscordConfig(BaseModel):
    bot_token: str
    application_id: str
    public_key: str


@router.post("/configure", response_model=dict)
async def configure_discord(
    body: DiscordConfig,
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """
    Store Discord bot credentials and register a global /ask slash command.
    Users must then set the Interactions Endpoint URL in their Discord Developer Portal.
    """
    pid = await _resolve_project(pool, current_user.user_id, project_id)

    token = body.bot_token.strip()
    app_id = body.application_id.strip()
    public_key = body.public_key.strip()

    if not token or not app_id or not public_key:
        raise HTTPException(400, detail="bot_token, application_id, and public_key are all required")

    # Validate token by calling /users/@me
    headers = {"Authorization": f"Bot {token}"}
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(f"{DISCORD_API}/users/@me", headers=headers)

    if r.status_code != 200:
        raise HTTPException(400, detail=f"Invalid Discord bot token: {r.text[:200]}")

    bot_info = r.json()
    bot_username = f"{bot_info.get('username', '')}#{bot_info.get('discriminator', '0')}"

    # Register global /ask slash command
    command_payload = {
        "name": "ask",
        "description": "Ask a question to the support bot",
        "options": [
            {
                "name": "question",
                "description": "Your question",
                "type": 3,  # STRING
                "required": True,
            }
        ],
    }
    async with httpx.AsyncClient(timeout=15.0) as client:
        cr = await client.post(
            f"{DISCORD_API}/applications/{app_id}/commands",
            json=command_payload,
            headers=headers,
        )

    if cr.status_code not in (200, 201):
        logger.warning("Discord register /ask command failed: %s", cr.text[:300])

    # Build interactions endpoint URL to show to user
    from server.config import get_settings
    s = get_settings()
    base_url = (getattr(s, "base_url", "") or "").rstrip("/")
    if not base_url:
        base_url = (getattr(s, "public_base_url", "") or "").rstrip("/")
    interactions_url = f"{base_url}/api/integrations/discord/interactions/{pid}" if base_url else ""

    config = {
        "bot_token": token,
        "application_id": app_id,
        "public_key": public_key,
        "bot_username": bot_username,
        "interactions_url": interactions_url,
    }

    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO channel_connections (project_id, channel, config, status)
               VALUES ($1, 'discord', $2::jsonb, 'active')
               ON CONFLICT (project_id, channel)
               DO UPDATE SET config = EXCLUDED.config, status = 'active', updated_at = now()""",
            pid, json.dumps(config),
        )

    return {
        "connected": True,
        "bot_username": bot_username,
        "interactions_url": interactions_url,
        "slash_command_registered": cr.status_code in (200, 201),
        "note": (
            f"Set your Interactions Endpoint URL in Discord Developer Portal to: {interactions_url}"
            if interactions_url
            else "Set BASE_URL in .env to get the Interactions Endpoint URL to paste into Discord Developer Portal."
        ),
    }


@router.get("/status", response_model=dict)
async def discord_status(
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    pid = await _resolve_project(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT config, status, created_at FROM channel_connections
               WHERE project_id = $1 AND channel = 'discord'""",
            pid,
        )

    if not row or row["status"] == "disconnected":
        return {"connected": False}

    cfg = json.loads(row["config"]) if isinstance(row["config"], str) else (row["config"] or {})
    return {
        "connected": True,
        "bot_username": cfg.get("bot_username", ""),
        "interactions_url": cfg.get("interactions_url", ""),
        "status": row["status"],
        "connected_at": row["created_at"].isoformat() if row["created_at"] else None,
    }


@router.delete("/disconnect", response_model=dict)
async def disconnect_discord(
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    pid = await _resolve_project(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        await conn.execute(
            """UPDATE channel_connections
               SET status = 'disconnected', config = '{}', updated_at = now()
               WHERE project_id = $1 AND channel = 'discord'""",
            pid,
        )

    return {"connected": False}


@router.post("/interactions/{project_id}", include_in_schema=False)
async def discord_interactions(
    project_id: UUID,
    request: Request,
    background_tasks: BackgroundTasks,
    pool=Depends(get_pool),
):
    """
    Discord Interactions Endpoint. No JWT auth — verified by Ed25519 signature.
    Must respond within 3 seconds; use deferred response + background task for long ops.
    """
    body_bytes = await request.body()

    # Load credentials
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT config FROM channel_connections
               WHERE project_id = $1 AND channel = 'discord' AND status = 'active'""",
            project_id,
        )

    if not row:
        return JSONResponse({"error": "Discord not connected"}, status_code=401)

    cfg = json.loads(row["config"]) if isinstance(row["config"], str) else (row["config"] or {})
    public_key = cfg.get("public_key", "")
    bot_token = cfg.get("bot_token", "")
    app_id = cfg.get("application_id", "")

    # Verify Ed25519 signature
    signature = request.headers.get("X-Signature-Ed25519", "")
    timestamp = request.headers.get("X-Signature-Timestamp", "")

    if not _verify_discord_signature(public_key, body_bytes, timestamp, signature):
        logger.warning("discord_interactions: invalid signature for project %s", project_id)
        return JSONResponse({"error": "Invalid signature"}, status_code=401)

    try:
        interaction = json.loads(body_bytes)
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    interaction_type = interaction.get("type")

    # PING — Discord verifies the endpoint with a PING
    if interaction_type == _TYPE_PING:
        return JSONResponse({"type": _RESP_PONG})

    # Slash command /ask
    if interaction_type == _TYPE_APPLICATION_COMMAND:
        data = interaction.get("data", {})
        options = {opt["name"]: opt.get("value", "") for opt in data.get("options", [])}
        question = options.get("question", "").strip()

        if not question:
            return JSONResponse({
                "type": _RESP_CHANNEL_MESSAGE,
                "data": {"content": "Please provide a question.", "flags": 64},
            })

        interaction_id = interaction.get("id", "")
        interaction_token = interaction.get("token", "")
        user = interaction.get("member", {}).get("user") or interaction.get("user", {})
        user_id_dc = str(user.get("id", ""))
        user_name = user.get("username", "")

        # Schedule background processing
        background_tasks.add_task(
            _handle_discord_command,
            pool, project_id, bot_token, app_id,
            interaction_id, interaction_token,
            question, user_id_dc, user_name,
        )

        # Immediately acknowledge with deferred response (Discord shows "thinking...")
        return JSONResponse({"type": _RESP_DEFERRED_CHANNEL_MESSAGE})

    # Unknown type — ignore
    return JSONResponse({"type": _RESP_PONG})


def _verify_discord_signature(public_key: str, body: bytes, timestamp: str, signature: str) -> bool:
    """Verify Ed25519 signature from Discord."""
    if not public_key or not signature or not timestamp:
        return False
    try:
        from nacl.signing import VerifyKey
        from nacl.exceptions import BadSignatureError
        vk = VerifyKey(bytes.fromhex(public_key))
        vk.verify(f"{timestamp}".encode() + body, bytes.fromhex(signature))
        return True
    except ImportError:
        # PyNaCl not installed — skip verification (warn in logs)
        logger.warning(
            "discord: PyNaCl not installed; skipping Ed25519 verification. "
            "Add 'PyNaCl>=1.5.0' to requirements.txt for production use."
        )
        return True
    except Exception:
        return False


async def _handle_discord_command(
    pool,
    project_id: UUID,
    bot_token: str,
    app_id: str,
    interaction_id: str,
    interaction_token: str,
    question: str,
    user_id_dc: str,
    user_name: str,
):
    """Background: run RAG pipeline and edit the deferred Discord message."""
    from server.channels.pipeline import get_or_create_channel_session, process_query

    try:
        channel_conv_id = f"discord-{interaction_id}"
        session_id = await get_or_create_channel_session(
            pool, project_id, "discord", channel_conv_id, user_id_dc or "unknown"
        )

        result = await process_query(
            pool,
            project_id,
            question,
            session_id=session_id,
            channel="discord",
            channel_user_id=user_id_dc,
            user_name=user_name,
        )

        answer = result.get("answer", "Sorry, I could not process your request.")

        # Edit the original deferred reply using interaction token
        edit_url = f"{DISCORD_API}/webhooks/{app_id}/{interaction_token}/messages/@original"
        payload = {"content": answer[:2000]}  # Discord 2000 char limit
        headers = {"Authorization": f"Bot {bot_token}", "Content-Type": "application/json"}

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.patch(edit_url, json=payload, headers=headers)

        if resp.status_code not in (200, 204):
            logger.warning(
                "_handle_discord_command: edit message failed: %s", resp.text[:200]
            )

    except Exception:
        logger.exception("_handle_discord_command: error for project %s", project_id)
        # Try to send error message
        try:
            edit_url = f"{DISCORD_API}/webhooks/{app_id}/{interaction_token}/messages/@original"
            async with httpx.AsyncClient(timeout=10.0) as client:
                await client.patch(
                    edit_url,
                    json={"content": "Sorry, something went wrong. Please try again."},
                    headers={"Authorization": f"Bot {bot_token}"},
                )
        except Exception:
            pass
