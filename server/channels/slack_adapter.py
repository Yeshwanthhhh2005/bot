"""
Slack channel adapter.
Handles incoming Slack events (messages, app_mentions) and sends responses.
Uses Slack's Web API for sending messages.
"""

import logging
from typing import Optional
from uuid import UUID

import httpx

from server.channels.base import ChannelAdapter, ChannelMessage, ChannelResponse

logger = logging.getLogger(__name__)

SLACK_API_BASE = "https://slack.com/api"


class SlackAdapter(ChannelAdapter):
    channel_name = "slack"

    def __init__(self, bot_token: str):
        self.bot_token = bot_token
        self.headers = {
            "Authorization": f"Bearer {bot_token}",
            "Content-Type": "application/json",
        }

    async def parse_incoming(self, raw_event: dict) -> ChannelMessage:
        """Parse a Slack event into a ChannelMessage."""
        event = raw_event.get("event", {})
        return ChannelMessage(
            text=event.get("text", "").strip(),
            project_id=raw_event["_botgpt_project_id"],  # injected by the route handler
            channel="slack",
            channel_user_id=event.get("user", "unknown"),
            channel_conversation_id=self._get_conversation_id(event),
            metadata={
                "slack_team_id": raw_event.get("team_id"),
                "slack_channel_id": event.get("channel"),
                "slack_thread_ts": event.get("thread_ts") or event.get("ts"),
                "slack_event_ts": event.get("ts"),
            },
        )

    def _get_conversation_id(self, event: dict) -> str:
        """Create a unique conversation ID from channel + thread."""
        channel_id = event.get("channel", "")
        thread_ts = event.get("thread_ts") or event.get("ts", "")
        return f"{channel_id}:{thread_ts}"

    async def format_response(self, response: ChannelResponse) -> dict:
        """Format for Slack's chat.postMessage API."""
        text = response.text

        if response.sources:
            source_list = ", ".join(response.sources[:3])
            text += f"\n\n_Sources: {source_list}_"

        if response.low_confidence:
            text += "\n\n_I'm not fully confident in this answer. Consider verifying with your team._"

        return {
            "text": text,
            "channel": response.metadata.get("slack_channel_id"),
            "thread_ts": response.metadata.get("slack_thread_ts"),
        }

    async def send_response(self, channel_conversation_id: str, response: ChannelResponse) -> None:
        """Send message via Slack Web API."""
        payload = await self.format_response(response)

        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{SLACK_API_BASE}/chat.postMessage",
                headers=self.headers,
                json=payload,
                timeout=10.0,
            )
            data = resp.json()
            if not data.get("ok"):
                logger.error("Slack API error: %s", data.get("error"))
                raise RuntimeError(f"Slack API error: {data.get('error')}")
