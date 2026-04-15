"""
Slack integration routes:
  GET  /api/integrations/slack/install      — generate OAuth install URL
  GET  /api/integrations/slack/callback     — OAuth callback (exchange code → token)
  POST /api/integrations/slack/events       — receive Slack events (NO auth — Slack calls this)
  GET  /api/integrations/slack/status       — connection status for a project
  DELETE /api/integrations/slack/disconnect — remove the connection
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import time
from uuid import UUID

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse

from server.auth import get_current_user
from server.database import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(tags=["integrations"])

SLACK_OAUTH_URL = "https://slack.com/oauth/v2/authorize"
SLACK_API_BASE = "https://slack.com/api"

_BOT_SCOPES = (
    "chat:write,app_mentions:read,channels:history,"
    "groups:history,im:history,mpim:history,users:read"
)


def _get_slack_settings():
    from server.config import get_settings
    s = get_settings()
    return {
        "client_id": getattr(s, "slack_client_id", ""),
        "client_secret": getattr(s, "slack_client_secret", ""),
        "signing_secret": getattr(s, "slack_signing_secret", ""),
        "base_url": getattr(s, "base_url", ""),
    }


def _make_state_token(project_id: str, user_id: str) -> str:
    """Encode project_id + user_id into a signed state token."""
    import base64
    from server.config import get_settings
    payload = f"{project_id}:{user_id}"
    # Sign with JWT secret so it can't be forged
    secret = (getattr(get_settings(), "supabase_jwt_secret", "") or "botgpt-state").encode()
    sig = hmac.new(secret, payload.encode(), hashlib.sha256).hexdigest()[:16]
    raw = f"{payload}:{sig}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _parse_state_token(state: str) -> tuple[str, str] | None:
    """Return (project_id, user_id) from state token, or None if invalid."""
    import base64
    from server.config import get_settings
    try:
        raw = base64.urlsafe_b64decode(state.encode()).decode()
        parts = raw.rsplit(":", 1)
        if len(parts) != 2:
            return None
        payload, sig = parts
        secret = (getattr(get_settings(), "supabase_jwt_secret", "") or "botgpt-state").encode()
        expected_sig = hmac.new(secret, payload.encode(), hashlib.sha256).hexdigest()[:16]
        if not hmac.compare_digest(sig, expected_sig):
            return None
        pid, uid = payload.split(":", 1)
        return pid, uid
    except Exception:
        return None


def _verify_slack_signature(signing_secret: str, request_body: bytes, timestamp: str, signature: str) -> bool:
    """Verify Slack's request signature (HMAC-SHA256)."""
    # Reject requests older than 5 minutes to prevent replay attacks
    try:
        if abs(time.time() - float(timestamp)) > 300:
            return False
    except (ValueError, TypeError):
        return False

    base_string = f"v0:{timestamp}:{request_body.decode('utf-8')}"
    expected = "v0=" + hmac.new(
        signing_secret.encode(),
        base_string.encode(),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


def _strip_bot_mention(text: str, bot_user_id: str) -> str:
    """Remove <@BOT_USER_ID> mention prefix from message text."""
    return re.sub(rf"<@{re.escape(bot_user_id)}>", "", text).strip()


# ── 1. Install URL ────────────────────────────────────────────────────────────

@router.get("/api/integrations/slack/install")
async def slack_install(
    request: Request,
    project_id: UUID = Query(...),
):
    """Generate a Slack OAuth install URL for the current user's project."""
    user = await get_current_user(request)
    slack = _get_slack_settings()

    if not slack["client_id"]:
        raise HTTPException(503, detail="Slack integration is not configured on this server")

    # Verify project belongs to user
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id FROM projects WHERE id = $1 AND user_id = $2",
            project_id, user["id"],
        )
    if not row:
        raise HTTPException(404, detail="Project not found")

    state = _make_state_token(str(project_id), str(user["id"]))

    # Determine redirect URI
    base = (slack["base_url"] or "").rstrip("/")
    if not base:
        base = str(request.base_url).rstrip("/")
    redirect_uri = f"{base}/api/integrations/slack/callback"

    install_url = (
        f"{SLACK_OAUTH_URL}"
        f"?client_id={slack['client_id']}"
        f"&scope={_BOT_SCOPES}"
        f"&redirect_uri={redirect_uri}"
        f"&state={state}"
    )
    return {"install_url": install_url}


# ── 2. OAuth Callback ─────────────────────────────────────────────────────────

@router.get("/api/integrations/slack/callback")
async def slack_callback(
    request: Request,
    code: str = Query(default=""),
    state: str = Query(default=""),
    error: str = Query(default=""),
):
    """Exchange OAuth code for bot token and store connection."""
    if error:
        return RedirectResponse(url="/app/integrations?slack=error")

    parsed = _parse_state_token(state)
    if not parsed:
        raise HTTPException(400, detail="Invalid OAuth state")

    project_id_str, user_id_str = parsed
    slack = _get_slack_settings()

    base = (slack["base_url"] or "").rstrip("/")
    if not base:
        base = str(request.base_url).rstrip("/")
    redirect_uri = f"{base}/api/integrations/slack/callback"

    # Exchange code for token
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{SLACK_API_BASE}/oauth.v2.access",
            data={
                "client_id": slack["client_id"],
                "client_secret": slack["client_secret"],
                "code": code,
                "redirect_uri": redirect_uri,
            },
            timeout=15.0,
        )
        data = resp.json()

    if not data.get("ok"):
        logger.error("Slack OAuth error: %s", data.get("error"))
        return RedirectResponse(url="/app/integrations?slack=error")

    bot_token = data["access_token"]
    workspace_id = data.get("team", {}).get("id", "")
    workspace_name = data.get("team", {}).get("name", "")
    bot_user_id = data.get("bot_user_id", "")

    # Store in channel_connections
    try:
        pool = await get_pool()
    except RuntimeError:
        return RedirectResponse(url="/app/integrations?slack=error")

    config = json.dumps({
        "workspace_id": workspace_id,
        "workspace_name": workspace_name,
        "bot_token": bot_token,
        "bot_user_id": bot_user_id,
    })

    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO channel_connections (project_id, channel, config, status)
                   VALUES ($1, 'slack', $2::jsonb, 'active')
                   ON CONFLICT (project_id, channel) DO UPDATE
                     SET config = EXCLUDED.config,
                         status = 'active',
                         updated_at = NOW()""",
                UUID(project_id_str), config,
            )
    except Exception:
        logger.exception("slack_callback: failed to store connection for project %s", project_id_str)
        return RedirectResponse(url="/app/integrations?slack=error")

    return RedirectResponse(url="/app/integrations?slack=connected")


# ── 3. Event Webhook ──────────────────────────────────────────────────────────

@router.post("/api/integrations/slack/events")
async def slack_events(request: Request, background_tasks: BackgroundTasks):
    """
    Receive Slack events.
    - Handles URL verification challenge (no-auth initial handshake).
    - Verifies request signature for all other requests.
    - Responds with 200 immediately and processes in background (Slack 3s timeout).
    """
    body_bytes = await request.body()

    try:
        payload = json.loads(body_bytes)
    except Exception:
        raise HTTPException(400, detail="Invalid JSON")

    # ── URL verification challenge (initial Slack setup) ──────────────────────
    if payload.get("type") == "url_verification":
        return JSONResponse({"challenge": payload.get("challenge", "")})

    # ── Verify Slack signature ─────────────────────────────────────────────────
    slack = _get_slack_settings()
    if slack["signing_secret"]:
        timestamp = request.headers.get("x-slack-request-timestamp", "")
        signature = request.headers.get("x-slack-signature", "")
        if not _verify_slack_signature(slack["signing_secret"], body_bytes, timestamp, signature):
            raise HTTPException(403, detail="Invalid Slack signature")

    # ── Handle event_callback ─────────────────────────────────────────────────
    if payload.get("type") != "event_callback":
        return JSONResponse({"ok": True})

    event = payload.get("event", {})
    event_type = event.get("type", "")

    # Only handle message events (and app_mention) without subtypes (ignore edits, deletions)
    if event_type not in ("message", "app_mention"):
        return JSONResponse({"ok": True})
    if event.get("subtype"):
        return JSONResponse({"ok": True})

    team_id = payload.get("team_id", "")
    if not team_id:
        return JSONResponse({"ok": True})

    # Respond 200 immediately; process in background to stay within 3s Slack timeout
    background_tasks.add_task(_handle_slack_event, payload, team_id)
    return JSONResponse({"ok": True})


async def _handle_slack_event(payload: dict, team_id: str) -> None:
    """Background task: look up project, process the query, send response."""
    try:
        pool = await get_pool()
    except RuntimeError:
        logger.error("_handle_slack_event: DB pool unavailable")
        return

    # Look up channel_connection by workspace_id
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """SELECT project_id, config FROM channel_connections
                   WHERE channel = 'slack' AND status = 'active'
                     AND config->>'workspace_id' = $1""",
                team_id,
            )
    except Exception:
        logger.exception("_handle_slack_event: DB lookup failed for team %s", team_id)
        return

    if not row:
        logger.warning("_handle_slack_event: no active Slack connection for team %s", team_id)
        return

    project_id: UUID = row["project_id"]
    cfg_raw = row["config"]
    config = json.loads(cfg_raw) if isinstance(cfg_raw, str) else (cfg_raw or {})

    bot_token = config.get("bot_token", "")
    bot_user_id = config.get("bot_user_id", "")

    event = payload.get("event", {})

    # Ignore messages from the bot itself
    if event.get("user") == bot_user_id:
        return
    # Ignore bot messages
    if event.get("bot_id"):
        return

    # Strip bot mention for app_mention events
    text = event.get("text", "").strip()
    if event.get("type") == "app_mention":
        text = _strip_bot_mention(text, bot_user_id)

    if not text:
        return

    # Sanitize text (remove HTML tags)
    text = re.sub(r"<[^>]+>", "", text).strip()
    if not text:
        return

    # Inject project_id so the adapter can parse it
    payload["_botgpt_project_id"] = project_id

    from server.channels.slack_adapter import SlackAdapter
    adapter = SlackAdapter(bot_token=bot_token)
    channel_msg = await adapter.parse_incoming(payload)

    # Get or create session via channel_session_map
    from server.channels.pipeline import get_or_create_channel_session, process_query
    try:
        session_id = await get_or_create_channel_session(
            pool,
            project_id,
            "slack",
            channel_msg.channel_conversation_id or "",
            channel_msg.channel_user_id,
        )
    except Exception:
        logger.exception("_handle_slack_event: session mapping failed for project %s", project_id)
        session_id = None

    # Run the RAG pipeline
    try:
        result = await process_query(
            pool=pool,
            project_id=project_id,
            question=text,
            session_id=session_id,
            channel="slack",
            channel_user_id=channel_msg.channel_user_id,
        )
    except Exception:
        logger.exception("_handle_slack_event: process_query failed for project %s", project_id)
        return

    from server.channels.base import ChannelResponse
    response = ChannelResponse(
        text=result["answer"],
        sources=result["sources"],
        confidence=result["confidence"],
        low_confidence=result["low_confidence"],
        session_id=result["session_id"],
        metadata=channel_msg.metadata,
    )

    try:
        await adapter.send_response(channel_msg.channel_conversation_id or "", response)
    except Exception:
        logger.exception("_handle_slack_event: send_response failed for project %s", project_id)


# ── 4. Status ─────────────────────────────────────────────────────────────────

@router.get("/api/integrations/slack/status")
async def slack_status(
    request: Request,
    project_id: UUID = Query(...),
):
    """Return Slack connection status for a project."""
    user = await get_current_user(request)

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")

    # Verify ownership
    async with pool.acquire() as conn:
        proj = await conn.fetchrow(
            "SELECT id FROM projects WHERE id = $1 AND user_id = $2",
            project_id, user["id"],
        )
    if not proj:
        raise HTTPException(404, detail="Project not found")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT config, status, created_at FROM channel_connections
               WHERE project_id = $1 AND channel = 'slack'""",
            project_id,
        )

    if not row:
        return {"connected": False}

    cfg_raw = row["config"]
    config = json.loads(cfg_raw) if isinstance(cfg_raw, str) else (cfg_raw or {})

    return {
        "connected": row["status"] == "active",
        "workspace_name": config.get("workspace_name", ""),
        "workspace_id": config.get("workspace_id", ""),
        "status": row["status"],
        "connected_at": row["created_at"].isoformat() if row["created_at"] else None,
    }


# ── 5. Disconnect ─────────────────────────────────────────────────────────────

@router.delete("/api/integrations/slack/disconnect")
async def slack_disconnect(
    request: Request,
    project_id: UUID = Query(...),
):
    """Revoke bot token and remove channel connection."""
    user = await get_current_user(request)

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")

    # Verify ownership
    async with pool.acquire() as conn:
        proj = await conn.fetchrow(
            "SELECT id FROM projects WHERE id = $1 AND user_id = $2",
            project_id, user["id"],
        )
    if not proj:
        raise HTTPException(404, detail="Project not found")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT config FROM channel_connections WHERE project_id = $1 AND channel = 'slack'",
            project_id,
        )

    if not row:
        raise HTTPException(404, detail="Slack is not connected for this project")

    cfg_raw = row["config"]
    config = json.loads(cfg_raw) if isinstance(cfg_raw, str) else (cfg_raw or {})
    bot_token = config.get("bot_token", "")

    # Best-effort: revoke bot token
    if bot_token:
        try:
            async with httpx.AsyncClient() as client:
                await client.post(
                    f"{SLACK_API_BASE}/auth.revoke",
                    headers={"Authorization": f"Bearer {bot_token}"},
                    timeout=10.0,
                )
        except Exception:
            logger.warning("slack_disconnect: failed to revoke token for project %s", project_id)

    # Remove from DB
    async with pool.acquire() as conn:
        await conn.execute(
            "DELETE FROM channel_connections WHERE project_id = $1 AND channel = 'slack'",
            project_id,
        )

    return {"disconnected": True}
