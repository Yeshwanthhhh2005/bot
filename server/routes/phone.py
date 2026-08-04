"""Phone voice channel (Twilio) — SCAFFOLD.

Turn-based phone calls on the shared brain: Twilio transcribes the caller's
speech (``<Gather input="speech">``), we run
``process_query(voice_mode=True, channel="phone")``, and speak the answer back.

This is inert until an operator wires Twilio — ``_phone_config`` returns None
when there's no active ``phone`` channel_connection, so every call politely
says it isn't set up. To finish wiring later:

  1. Buy a Twilio number with Voice.
  2. Insert a channel_connections row: channel='phone', status='active',
     config={"account_sid": ..., "auth_token": ..., "phone_number": ...,
             "greeting": "optional custom greeting"}.
  3. Point the number's Voice webhook ("A CALL COMES IN", HTTP POST) at
     https://<host>/api/phone/{project_id}/incoming

Upgrade path: swap the Twilio ``<Say>`` (Amazon Polly) for ``<Play>`` of our
own OpenAI TTS so the phone voice matches the widget voice.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
from typing import Optional
from uuid import UUID
from xml.sax.saxutils import escape

from fastapi import APIRouter, Header, Request
from fastapi.responses import Response

from server.database import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/phone", tags=["phone"])

# Twilio built-in TTS voice (Amazon Polly). Consistent-with-widget OpenAI voice
# is the documented upgrade (use <Play> of /api/widget/tts instead of <Say>).
SAY_VOICE = "Polly.Joanna"


def _twiml(body: str, status: int = 200) -> Response:
    return Response(
        content='<?xml version="1.0" encoding="UTF-8"?><Response>' + body + "</Response>",
        media_type="text/xml",
        status_code=status,
    )


def _verify_twilio(url: str, params: dict, sig: str, auth_token: str) -> bool:
    """Validate the request came from Twilio (same HMAC-SHA1 scheme as WhatsApp)."""
    if not auth_token:
        return False
    try:
        s = url + "".join(k + str(v) for k, v in sorted(params.items()))
        expected = base64.b64encode(
            hmac.new(auth_token.encode("utf-8"), s.encode("utf-8"), hashlib.sha1).digest()
        ).decode("utf-8")
        return hmac.compare_digest(expected, sig or "")
    except Exception:
        logger.exception("phone: signature verification error")
        return False


async def _phone_config(project_id: UUID) -> Optional[dict]:
    """Active 'phone' channel connection config, or None (scaffold => None)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        return None
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT config FROM channel_connections"
                " WHERE project_id = $1 AND channel = 'phone' AND status = 'active'",
                project_id,
            )
    except Exception:
        # channel_connections may not exist / query error — treat as not set up.
        return None
    if not row:
        return None
    raw = row["config"]
    return json.loads(raw) if isinstance(raw, str) else (raw or {})


def _gather(project_id: UUID, prompt: str) -> str:
    return (
        f'<Gather input="speech" speechTimeout="auto" language="en-US" '
        f'action="/api/phone/{project_id}/respond" method="POST">'
        f'<Say voice="{SAY_VOICE}">{escape(prompt)}</Say></Gather>'
    )


@router.post("/{project_id}/incoming")
async def phone_incoming(
    project_id: UUID,
    request: Request,
    x_twilio_signature: Optional[str] = Header(None),
) -> Response:
    """Inbound call entrypoint: greet + start listening (or say it's not set up)."""
    cfg = await _phone_config(project_id)
    if not cfg:
        return _twiml(
            f'<Say voice="{SAY_VOICE}">Voice calling is not set up for this number yet. '
            f'Goodbye.</Say><Hangup/>'
        )
    form = dict(await request.form())
    if not _verify_twilio(str(request.url), form, x_twilio_signature or "", str(cfg.get("auth_token", ""))):
        return _twiml("<Hangup/>", status=403)
    greeting = cfg.get("greeting") or "Hi! Thanks for calling. How can I help you today?"
    return _twiml(
        _gather(project_id, greeting)
        + f'<Say voice="{SAY_VOICE}">Sorry, I didn\'t catch that. Goodbye.</Say>'
    )


@router.post("/{project_id}/respond")
async def phone_respond(
    project_id: UUID,
    request: Request,
    x_twilio_signature: Optional[str] = Header(None),
) -> Response:
    """Handle one spoken turn: transcript -> shared brain -> spoken answer -> loop."""
    cfg = await _phone_config(project_id)
    if not cfg:
        return _twiml("<Hangup/>")
    form = dict(await request.form())
    if not _verify_twilio(str(request.url), form, x_twilio_signature or "", str(cfg.get("auth_token", ""))):
        return _twiml("<Hangup/>", status=403)

    speech = (form.get("SpeechResult") or "").strip()
    if not speech:
        return _twiml(
            _gather(project_id, "Sorry, I didn't catch that. Please say it again.")
            + "<Hangup/>"
        )

    try:
        from server.channels.pipeline import process_query
        pool = await get_pool()
        result = await process_query(pool, project_id, speech, channel="phone", voice_mode=True)
        answer = (result.get("answer") or "").strip() or "Sorry, I don't have an answer for that."
    except Exception:
        logger.exception("phone_respond: process_query failed for %s", project_id)
        answer = "Sorry, something went wrong. Please try again."

    return _twiml(
        f'<Say voice="{SAY_VOICE}">{escape(answer)}</Say>'
        + _gather(project_id, "Anything else?")
        + f'<Say voice="{SAY_VOICE}">Thanks for calling. Goodbye.</Say>'
    )
