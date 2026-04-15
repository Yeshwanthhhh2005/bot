"""
WhatsApp channel adapter (Twilio WhatsApp Business API).

Incoming messages arrive as Twilio form-encoded webhook payloads.
Outgoing messages are sent via the Twilio REST API.

Required credentials (stored in channel_connections.config JSONB):
  {
    "account_sid":   "ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
    "auth_token":    "...",
    "phone_number":  "whatsapp:+14155238886"   # Twilio WhatsApp sender
  }
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
from typing import Optional
from urllib.parse import urlencode
from uuid import UUID

import httpx

from server.channels.base import ChannelAdapter, ChannelMessage, ChannelResponse

logger = logging.getLogger(__name__)

# WhatsApp has a 1600-character limit per message
_WA_MAX_CHARS = 1600


class WhatsAppAdapter(ChannelAdapter):
    channel_name = "whatsapp"

    def __init__(self, account_sid: str, auth_token: str, phone_number: str):
        self.account_sid = account_sid
        self.auth_token = auth_token
        # Ensure the sender is in whatsapp: prefix format
        if not phone_number.startswith("whatsapp:"):
            phone_number = f"whatsapp:{phone_number}"
        self.phone_number = phone_number

    # ── Twilio signature verification ────────────────────────────────────────

    def verify_signature(self, url: str, params: dict, x_twilio_signature: str) -> bool:
        """
        Validate that the webhook request came from Twilio.
        https://www.twilio.com/docs/usage/webhooks/webhooks-security
        """
        try:
            # Build the string to sign: URL + sorted key/value pairs
            sorted_params = sorted(params.items())
            s = url + "".join(k + v for k, v in sorted_params)
            expected = base64.b64encode(
                hmac.new(
                    self.auth_token.encode("utf-8"),
                    s.encode("utf-8"),
                    hashlib.sha1,
                ).digest()
            ).decode("utf-8")
            return hmac.compare_digest(expected, x_twilio_signature)
        except Exception:
            logger.exception("WhatsAppAdapter: signature verification failed")
            return False

    # ── ChannelAdapter interface ─────────────────────────────────────────────

    async def parse_incoming(self, raw_request: dict) -> ChannelMessage:
        """
        Parse Twilio WhatsApp webhook form fields into ChannelMessage.

        Expected Twilio fields (subset):
          From        — sender's WhatsApp number, e.g. "whatsapp:+15551234567"
          Body        — message text
          MessageSid  — unique message ID
          AccountSid  — Twilio account SID
          ProfileName — sender's WhatsApp display name (optional)
          WaId        — sender's raw phone digits (no country prefix)
          To          — recipient number (our Twilio sender)
        """
        from_wa = raw_request.get("From", "")   # "whatsapp:+15551234567"
        body = raw_request.get("Body", "").strip()
        msg_sid = raw_request.get("MessageSid", "")
        profile_name = raw_request.get("ProfileName", "")
        to_wa = raw_request.get("To", self.phone_number)

        # channel_user_id: strip the "whatsapp:" prefix for a clean phone number
        channel_user_id = from_wa.replace("whatsapp:", "").strip() or from_wa

        # Use the sender number as the conversation ID (one conversation per sender)
        channel_conversation_id = from_wa

        # Derive project_id from the recipient phone number (stored in channel_connections)
        # The caller (whatsapp routes) will supply project_id before calling parse_incoming;
        # we embed it in metadata so the route layer can pass it to get_or_create_channel_session.
        return ChannelMessage(
            text=body,
            project_id=raw_request.get("_project_id"),  # injected by webhook handler
            channel=self.channel_name,
            channel_user_id=channel_user_id,
            channel_conversation_id=channel_conversation_id,
            user_name=profile_name or None,
            metadata={
                "message_sid": msg_sid,
                "to": to_wa,
                "from": from_wa,
            },
        )

    async def format_response(self, response: ChannelResponse) -> dict:
        """Truncate to WhatsApp's 1600-char limit."""
        text = response.text
        if len(text) > _WA_MAX_CHARS:
            text = text[: _WA_MAX_CHARS - 3] + "..."
        return {"body": text}

    async def send_response(
        self,
        channel_conversation_id: str,
        response: ChannelResponse,
    ) -> None:
        """
        Send a reply to the WhatsApp user via the Twilio Messages API.
        channel_conversation_id is the user's "whatsapp:+E164" string.
        """
        formatted = await self.format_response(response)
        url = f"https://api.twilio.com/2010-04-01/Accounts/{self.account_sid}/Messages.json"
        payload = {
            "From": self.phone_number,
            "To": channel_conversation_id,
            "Body": formatted["body"],
        }
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    url,
                    data=payload,
                    auth=(self.account_sid, self.auth_token),
                )
                if resp.status_code not in (200, 201):
                    logger.error(
                        "WhatsAppAdapter.send_response: Twilio error %s — %s",
                        resp.status_code,
                        resp.text[:300],
                    )
                else:
                    logger.info(
                        "WhatsAppAdapter.send_response: sent to %s", channel_conversation_id
                    )
        except Exception:
            logger.exception(
                "WhatsAppAdapter.send_response: HTTP error sending to %s",
                channel_conversation_id,
            )


def adapter_from_config(config: dict) -> WhatsAppAdapter:
    """Build a WhatsAppAdapter from a channel_connections.config dict."""
    return WhatsAppAdapter(
        account_sid=config["account_sid"],
        auth_token=config["auth_token"],
        phone_number=config["phone_number"],
    )
