"""
Email integration routes (SMTP outbound + generic inbound webhook).

POST   /api/integrations/email/configure?project_id=         — store SMTP credentials + test connection
GET    /api/integrations/email/status?project_id=            — connection info
DELETE /api/integrations/email/disconnect?project_id=        — remove credentials
POST   /api/integrations/email/inbound/{project_id}          — receive inbound email (from Mailgun / SendGrid / etc.) — NO auth
POST   /api/integrations/email/send-test?project_id=         — send a test email via stored SMTP config

Inbound email JSON format (generic, compatible with Mailgun/SendGrid/Postmark parse):
  { "from": "user@example.com", "subject": "...", "body": "...", "name": "..." }
"""
from __future__ import annotations

import asyncio
import json
import logging
import smtplib
import ssl
from email.message import EmailMessage
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from server.auth import get_current_user, TokenData
from server.database import get_pool
from server.permissions import check_project_permission

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/integrations/email", tags=["Email"])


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


class EmailConfig(BaseModel):
    smtp_host: str
    smtp_port: int = 587
    smtp_username: str
    smtp_password: str
    from_email: str
    from_name: str = "Support Bot"
    use_tls: bool = True   # STARTTLS on port 587; set False + port 465 for SSL


def _send_email_sync(config: dict, to_email: str, subject: str, body: str) -> None:
    """Synchronous SMTP send — run via asyncio.run_in_executor."""
    host = config["smtp_host"]
    port = int(config.get("smtp_port", 587))
    username = config["smtp_username"]
    password = config["smtp_password"]
    from_email = config["from_email"]
    from_name = config.get("from_name", "Support Bot")
    use_tls = config.get("use_tls", True)

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{from_name} <{from_email}>"
    msg["To"] = to_email
    msg.set_content(body)

    if use_tls:
        # STARTTLS (port 587 default)
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.ehlo()
            server.starttls(context=ssl.create_default_context())
            server.ehlo()
            server.login(username, password)
            server.send_message(msg)
    else:
        # SSL (port 465 default)
        ctx = ssl.create_default_context()
        with smtplib.SMTP_SSL(host, port, context=ctx, timeout=15) as server:
            server.login(username, password)
            server.send_message(msg)


def _test_smtp_sync(config: dict) -> dict:
    """Test SMTP credentials without sending. Returns {"ok": True} or {"ok": False, "error": "..."}."""
    try:
        host = config["smtp_host"]
        port = int(config.get("smtp_port", 587))
        username = config["smtp_username"]
        password = config["smtp_password"]
        use_tls = config.get("use_tls", True)

        if use_tls:
            with smtplib.SMTP(host, port, timeout=10) as server:
                server.ehlo()
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
                server.login(username, password)
        else:
            ctx = ssl.create_default_context()
            with smtplib.SMTP_SSL(host, port, context=ctx, timeout=10) as server:
                server.login(username, password)

        return {"ok": True}
    except smtplib.SMTPAuthenticationError as e:
        return {"ok": False, "error": f"Authentication failed: {e}"}
    except smtplib.SMTPConnectError as e:
        return {"ok": False, "error": f"Cannot connect to {config.get('smtp_host')}: {e}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@router.post("/configure", response_model=dict)
async def configure_email(
    body: EmailConfig,
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """Store SMTP credentials and validate the connection."""
    pid = await _resolve_project(pool, current_user.user_id, project_id)

    config_dict = {
        "smtp_host": body.smtp_host.strip(),
        "smtp_port": body.smtp_port,
        "smtp_username": body.smtp_username.strip(),
        "smtp_password": body.smtp_password,
        "from_email": body.from_email.strip(),
        "from_name": body.from_name.strip() or "Support Bot",
        "use_tls": body.use_tls,
    }

    # Test SMTP in executor (synchronous)
    loop = asyncio.get_event_loop()
    test_result = await loop.run_in_executor(None, _test_smtp_sync, config_dict)

    if not test_result.get("ok"):
        raise HTTPException(
            400,
            detail=f"SMTP connection failed: {test_result.get('error', 'unknown error')}",
        )

    # Build inbound webhook URL
    from server.config import get_settings
    s = get_settings()
    base_url = (getattr(s, "base_url", "") or "").rstrip("/")
    if not base_url:
        base_url = (getattr(s, "public_base_url", "") or "").rstrip("/")
    inbound_url = f"{base_url}/api/integrations/email/inbound/{pid}" if base_url else ""

    config_dict["inbound_url"] = inbound_url

    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO channel_connections (project_id, channel, config, status)
               VALUES ($1, 'email', $2::jsonb, 'active')
               ON CONFLICT (project_id, channel)
               DO UPDATE SET config = EXCLUDED.config, status = 'active', updated_at = now()""",
            pid, json.dumps(config_dict),
        )

    return {
        "connected": True,
        "from_email": body.from_email.strip(),
        "from_name": config_dict["from_name"],
        "inbound_url": inbound_url,
        "note": (
            f"Forward incoming support emails to this inbound webhook: {inbound_url}"
            if inbound_url
            else "Set BASE_URL in .env to get your inbound webhook URL."
        ),
    }


@router.get("/status", response_model=dict)
async def email_status(
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    pid = await _resolve_project(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT config, status, created_at FROM channel_connections
               WHERE project_id = $1 AND channel = 'email'""",
            pid,
        )

    if not row or row["status"] == "disconnected":
        return {"connected": False}

    cfg = json.loads(row["config"]) if isinstance(row["config"], str) else (row["config"] or {})
    return {
        "connected": True,
        "from_email": cfg.get("from_email", ""),
        "from_name": cfg.get("from_name", ""),
        "smtp_host": cfg.get("smtp_host", ""),
        "inbound_url": cfg.get("inbound_url", ""),
        "status": row["status"],
        "connected_at": row["created_at"].isoformat() if row["created_at"] else None,
    }


@router.delete("/disconnect", response_model=dict)
async def disconnect_email(
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    pid = await _resolve_project(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        await conn.execute(
            """UPDATE channel_connections
               SET status = 'disconnected', config = '{}', updated_at = now()
               WHERE project_id = $1 AND channel = 'email'""",
            pid,
        )

    return {"connected": False}


@router.post("/inbound/{project_id}", include_in_schema=False)
async def email_inbound(
    project_id: UUID,
    request: Request,
    background_tasks: BackgroundTasks,
    pool=Depends(get_pool),
):
    """
    Receive inbound email from Mailgun / SendGrid Inbound Parse / Postmark / etc.
    Accepts JSON: {"from": "...", "subject": "...", "body": "...", "name": "..."}
    Also accepts Mailgun multipart form fields: sender, subject, body-plain, From.
    Returns 200 immediately; RAG pipeline runs in background.
    """
    content_type = request.headers.get("content-type", "")
    if "multipart" in content_type or "application/x-www-form-urlencoded" in content_type:
        form = await request.form()
        from_email = str(form.get("sender") or form.get("From") or "")
        subject = str(form.get("subject") or form.get("Subject") or "")
        body = str(form.get("body-plain") or form.get("stripped-text") or form.get("text") or "")
        sender_name = str(form.get("name") or "")
    else:
        try:
            data = await request.json()
        except Exception:
            return {"ok": True}
        from_email = str(data.get("from") or data.get("sender") or "")
        subject = str(data.get("subject") or "")
        body = str(data.get("body") or data.get("text") or data.get("body-plain") or "")
        sender_name = str(data.get("name") or "")

    if not from_email or not body.strip():
        return {"ok": True}

    background_tasks.add_task(
        _handle_inbound_email,
        pool, project_id, from_email, subject, body, sender_name,
    )
    return {"ok": True}


class SendTestBody(BaseModel):
    to_email: str


@router.post("/send-test", response_model=dict)
async def send_test_email(
    body: SendTestBody,
    project_id: Optional[str] = Query(None),
    pool=Depends(get_pool),
    current_user: TokenData = Depends(_auth),
):
    """Send a test email via the stored SMTP configuration."""
    pid = await _resolve_project(pool, current_user.user_id, project_id)

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT config FROM channel_connections
               WHERE project_id = $1 AND channel = 'email' AND status = 'active'""",
            pid,
        )

    if not row:
        raise HTTPException(400, detail="Email integration not configured")

    cfg = json.loads(row["config"]) if isinstance(row["config"], str) else (row["config"] or {})

    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(
            None,
            _send_email_sync,
            cfg,
            body.to_email.strip(),
            "BotPlexus Email Integration Test",
            "This is a test email from your BotPlexus email integration. Your SMTP configuration is working correctly!",
        )
    except Exception as e:
        raise HTTPException(400, detail=f"Failed to send test email: {e}")

    return {"sent": True, "to": body.to_email.strip()}


async def _handle_inbound_email(
    pool,
    project_id: UUID,
    from_email: str,
    subject: str,
    body: str,
    sender_name: str,
):
    """Background: run RAG pipeline on email body and reply via SMTP."""
    from server.channels.pipeline import get_or_create_channel_session, process_query

    try:
        question = body.strip()
        if not question:
            return

        # Use from_email as both conversation ID and user ID
        session_id = await get_or_create_channel_session(
            pool, project_id, "email", from_email, from_email
        )

        result = await process_query(
            pool,
            project_id,
            question,
            session_id=session_id,
            channel="email",
            channel_user_id=from_email,
            user_name=sender_name or from_email,
        )

        answer = result.get("answer", "Thank you for your email. We'll get back to you shortly.")

        # Load SMTP config and send reply
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """SELECT config FROM channel_connections
                   WHERE project_id = $1 AND channel = 'email' AND status = 'active'""",
                project_id,
            )

        if not row:
            return

        cfg = json.loads(row["config"]) if isinstance(row["config"], str) else (row["config"] or {})

        reply_subject = f"Re: {subject}" if subject and not subject.lower().startswith("re:") else subject or "Your Support Request"
        reply_body = (
            f"Hello{f' {sender_name}' if sender_name else ''},\n\n"
            f"{answer}\n\n"
            f"---\nThis response was generated automatically by our support bot.\n"
            f"If you need further assistance, please reply to this email."
        )

        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None, _send_email_sync, cfg, from_email, reply_subject, reply_body
        )
        logger.info("Email reply sent to %s for project %s", from_email, project_id)

    except Exception:
        logger.exception("_handle_inbound_email: error for project %s", project_id)
