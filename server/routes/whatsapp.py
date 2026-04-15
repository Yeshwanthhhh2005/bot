"""
WhatsApp Business API integration routes — Phase 6.

POST   /api/integrations/whatsapp/configure          — save Twilio credentials (Business+ plan)
POST   /api/integrations/whatsapp/webhook/{project_id} — Twilio webhook (NO auth)
GET    /api/integrations/whatsapp/status             — connection info
DELETE /api/integrations/whatsapp/disconnect         — remove credentials
"""
from __future__ import annotations

import json
import logging
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel

from server.auth import get_current_user, TokenData
from server.database import get_pool
from server.permissions import check_project_permission
from server.usage import get_plan_for_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/integrations/whatsapp", tags=["WhatsApp"])

# Plans allowed to use WhatsApp integration
_WHATSAPP_PLANS = {"business", "scale", "enterprise"}


# ── Helpers ───────────────────────────────────────────────────────────────────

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


# ── Models ────────────────────────────────────────────────────────────────────

class WhatsAppConfig(BaseModel):
    account_sid: str
    auth_token: str
    phone_number: str   # E.164 format, e.g. "+14155238886"


# ── Configure ─────────────────────────────────────────────────────────────────

@router.post("/configure", response_model=dict)
async def configure_whatsapp(
    body: WhatsAppConfig,
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """Store Twilio WhatsApp credentials. Requires Business plan or above."""
    pid = await _resolve_project(pool, current_user.user_id, project_id)

    # Plan gate
    plan = await get_plan_for_user(pool, current_user.user_id)
    plan_id = plan.get("id", "free") if plan else "free"
    if plan_id not in _WHATSAPP_PLANS:
        raise HTTPException(
            403,
            detail=f"WhatsApp integration requires Business plan or above (current: {plan_id})",
        )

    # Normalise phone number
    phone = body.phone_number.strip()
    if not phone.startswith("+"):
        phone = f"+{phone}"

    config = {
        "account_sid": body.account_sid.strip(),
        "auth_token": body.auth_token.strip(),
        "phone_number": phone,
    }

    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO channel_connections (project_id, channel, config, status)
               VALUES ($1, 'whatsapp', $2::jsonb, 'active')
               ON CONFLICT (project_id, channel)
               DO UPDATE SET config = EXCLUDED.config, status = 'active', updated_at = now()""",
            pid, json.dumps(config),
        )

    # Compute the webhook URL to show to the user
    from server.config import get_settings
    s = get_settings()
    base_url = (getattr(s, "public_base_url", "") or "").rstrip("/")
    webhook_url = f"{base_url}/api/integrations/whatsapp/webhook/{pid}"

    return {
        "connected": True,
        "phone_number": phone,
        "webhook_url": webhook_url,
        "note": "Set this URL as your Twilio WhatsApp webhook (HTTP POST, all messages).",
    }


# ── Status ────────────────────────────────────────────────────────────────────

@router.get("/status", response_model=dict)
async def whatsapp_status(
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """Return WhatsApp connection status for the project."""
    pid = await _resolve_project(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT config, status, created_at, updated_at
               FROM channel_connections
               WHERE project_id = $1 AND channel = 'whatsapp'""",
            pid,
        )

    if not row or row["status"] == "disconnected":
        return {"connected": False}

    raw_cfg = row["config"]
    cfg = json.loads(raw_cfg) if isinstance(raw_cfg, str) else (raw_cfg or {})

    from server.config import get_settings
    s = get_settings()
    base_url = (getattr(s, "public_base_url", "") or "").rstrip("/")
    webhook_url = f"{base_url}/api/integrations/whatsapp/webhook/{pid}"

    return {
        "connected": True,
        "phone_number": cfg.get("phone_number", ""),
        "status": row["status"],
        "connected_at": row["created_at"].isoformat() if row["created_at"] else None,
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
        "webhook_url": webhook_url,
    }


# ── Disconnect ────────────────────────────────────────────────────────────────

@router.delete("/disconnect", response_model=dict)
async def disconnect_whatsapp(
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """Remove WhatsApp integration credentials."""
    pid = await _resolve_project(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        await conn.execute(
            """UPDATE channel_connections
               SET status = 'disconnected', config = '{}', updated_at = now()
               WHERE project_id = $1 AND channel = 'whatsapp'""",
            pid,
        )

    return {"connected": False}


# ── Webhook (NO auth — called by Twilio) ─────────────────────────────────────

@router.post("/webhook/{project_id}", include_in_schema=False)
async def whatsapp_webhook(
    project_id: UUID,
    request: Request,
    background_tasks: BackgroundTasks,
    x_twilio_signature: Optional[str] = Header(None),
    pool=Depends(get_pool),
):
    """
    Twilio WhatsApp message webhook. No JWT auth — validated by Twilio signature.
    Twilio sends form-encoded bodies; we return TwiML 200 immediately and handle
    the pipeline in a background task.
    """
    from fastapi.responses import Response as _Resp

    # Parse form body
    form = await request.form()
    params = dict(form)

    # Load channel credentials
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT config FROM channel_connections
               WHERE project_id = $1 AND channel = 'whatsapp' AND status = 'active'""",
            project_id,
        )

    if not row:
        logger.warning("whatsapp_webhook: no active WhatsApp connection for project %s", project_id)
        return _Resp(content="<Response/>", media_type="text/xml", status_code=200)

    raw_cfg = row["config"]
    cfg = json.loads(raw_cfg) if isinstance(raw_cfg, str) else (raw_cfg or {})

    # Verify Twilio signature
    from server.channels.whatsapp_adapter import adapter_from_config
    adapter = adapter_from_config(cfg)

    if x_twilio_signature:
        url = str(request.url)
        if not adapter.verify_signature(url, params, x_twilio_signature):
            logger.warning(
                "whatsapp_webhook: invalid Twilio signature for project %s", project_id
            )
            return _Resp(content="<Response/>", media_type="text/xml", status_code=403)
    else:
        logger.warning(
            "whatsapp_webhook: missing X-Twilio-Signature for project %s — rejecting", project_id
        )
        return _Resp(content="<Response/>", media_type="text/xml", status_code=403)

    # Must have a message body
    body_text = params.get("Body", "").strip()
    if not body_text:
        return _Resp(content="<Response/>", media_type="text/xml", status_code=200)

    # Inject project_id for parse_incoming
    params["_project_id"] = project_id

    # Hand off to background task so Twilio gets a fast 200
    background_tasks.add_task(_handle_whatsapp_message, pool, adapter, project_id, params)

    # Twilio ignores the body when we use the API to send replies, but a valid
    # TwiML 200 is required to acknowledge receipt.
    return _Resp(content="<Response/>", media_type="text/xml", status_code=200)


async def _handle_whatsapp_message(pool, adapter, project_id: UUID, params: dict):
    """Background task: run RAG pipeline and send WhatsApp reply."""
    from server.channels.pipeline import get_or_create_channel_session, process_query
    from server.channels.base import ChannelResponse

    try:
        msg = await adapter.parse_incoming(params)
        if not msg.text:
            return

        session_id = await get_or_create_channel_session(
            pool,
            project_id,
            "whatsapp",
            msg.channel_conversation_id,
            msg.channel_user_id,
        )

        result = await process_query(
            pool,
            project_id,
            msg.text,
            session_id=session_id,
            channel="whatsapp",
            channel_user_id=msg.channel_user_id,
            user_name=msg.user_name,
        )

        channel_resp = ChannelResponse(
            text=result["answer"],
            sources=result.get("sources", []),
            confidence=result.get("confidence", 0.0),
            low_confidence=result.get("low_confidence", False),
            session_id=result.get("session_id"),
        )
        await adapter.send_response(msg.channel_conversation_id, channel_resp)

    except Exception:
        logger.exception(
            "_handle_whatsapp_message: unhandled error for project %s", project_id
        )
