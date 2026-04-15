"""Web widget channel adapter (existing functionality, wrapped in adapter pattern)."""

from uuid import UUID
from server.channels.base import ChannelAdapter, ChannelMessage, ChannelResponse


class WebWidgetAdapter(ChannelAdapter):
    channel_name = "widget"

    async def parse_incoming(self, raw_request: dict) -> ChannelMessage:
        return ChannelMessage(
            text=raw_request["question"],
            project_id=raw_request["project_id"],
            channel="widget",
            channel_user_id=raw_request.get("visitor_id", "anonymous"),
            session_id=raw_request.get("session_id"),
        )

    async def format_response(self, response: ChannelResponse) -> dict:
        return {
            "answer": response.text,
            "sources": response.sources,
            "confidence": response.confidence,
            "low_confidence": response.low_confidence,
            "actions_taken": response.actions_taken,
            "session_id": str(response.session_id) if response.session_id else None,
        }

    async def send_response(self, channel_conversation_id: str, response: ChannelResponse) -> None:
        # Widget responses are returned inline, not sent async
        pass
