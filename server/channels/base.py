"""
Base channel adapter. All channels (web widget, Slack, WhatsApp, etc.)
implement this interface to route messages through the same RAG pipeline.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from uuid import UUID
from typing import Optional


@dataclass
class ChannelMessage:
    """Normalized inbound message from any channel."""
    text: str
    project_id: UUID
    channel: str                          # "widget", "slack", "whatsapp", "email", etc.
    channel_user_id: str                  # Unique user ID within the channel (e.g., Slack user ID)
    channel_conversation_id: Optional[str] = None  # Channel's own conversation/thread ID
    session_id: Optional[UUID] = None     # BotPlexus session ID (mapped from channel conversation)
    user_name: Optional[str] = None
    user_email: Optional[str] = None
    metadata: dict = field(default_factory=dict)


@dataclass
class ChannelResponse:
    """Normalized outbound response to send back to the channel."""
    text: str
    sources: list = field(default_factory=list)
    confidence: float = 0.0
    low_confidence: bool = False
    actions_taken: list = field(default_factory=list)
    session_id: Optional[UUID] = None
    metadata: dict = field(default_factory=dict)


class ChannelAdapter(ABC):
    """
    Base class for all channel adapters.
    Subclasses handle channel-specific message parsing and response formatting.
    The RAG pipeline is shared — adapters don't call OpenAI directly.
    """

    channel_name: str = "unknown"

    @abstractmethod
    async def parse_incoming(self, raw_request: dict) -> ChannelMessage:
        """Parse a channel-specific incoming request into a normalized ChannelMessage."""
        pass

    @abstractmethod
    async def format_response(self, response: ChannelResponse) -> dict:
        """Format a ChannelResponse into the channel-specific response format."""
        pass

    @abstractmethod
    async def send_response(self, channel_conversation_id: str, response: ChannelResponse) -> None:
        """Send the response back to the channel (for async channels that don't respond inline)."""
        pass
