"""
BotPlexus Python SDK

Minimal usage::

    from botgpt import BotPlexus

    bot = BotPlexus(project_id="proj_...", base_url="https://your-instance.com")
    result = bot.ask("How do I reset my password?")
    print(result.answer)

Streaming usage::

    for token in bot.stream("How do I reset my password?"):
        print(token, end="", flush=True)

Async usage::

    import asyncio
    from botgpt import AsyncBotPlexus

    async def main():
        bot = AsyncBotPlexus(project_id="proj_...", base_url="https://your-instance.com")
        result = await bot.ask("How do I reset my password?")
        print(result.answer)

    asyncio.run(main())
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import AsyncIterator, Iterator, Optional

import httpx


@dataclass
class AskResult:
    answer: str
    session_id: Optional[str] = None
    message_id: Optional[str] = None
    sources: list[str] = field(default_factory=list)
    low_confidence: bool = False
    suggested_topics: list[str] = field(default_factory=list)
    action_taken: Optional[str] = None


class BotPlexus:
    """Synchronous BotPlexus client."""

    def __init__(
        self,
        project_id: str,
        base_url: str,
        *,
        session_id: Optional[str] = None,
        timeout: float = 30.0,
    ) -> None:
        self.project_id = project_id
        self.base_url = base_url.rstrip("/")
        self.session_id = session_id
        self._timeout = timeout

    @property
    def current_session_id(self) -> Optional[str]:
        return self.session_id

    def reset_session(self) -> None:
        """Start a fresh conversation."""
        self.session_id = None

    def ask(self, question: str) -> AskResult:
        """Ask a question and wait for the full answer."""
        result = AskResult(answer="")
        for event in self._stream_raw(question):
            etype = event.get("type")
            if etype == "session_id":
                self.session_id = event.get("content")
                result.session_id = self.session_id
            elif etype == "token":
                result.answer += event.get("content", "")
            elif etype == "message_id":
                result.message_id = event.get("content")
            elif etype == "done":
                result.low_confidence = event.get("low_confidence", False)
                result.suggested_topics = event.get("suggested_topics") or []
                result.action_taken = event.get("action_taken")
                if event.get("session_id"):
                    self.session_id = event["session_id"]
                    result.session_id = self.session_id
            elif etype == "error":
                raise RuntimeError(f"BotPlexus error: {event.get('content', 'unknown')}")
        return result

    def stream(self, question: str) -> Iterator[str]:
        """Yield text tokens as they arrive."""
        for event in self._stream_raw(question):
            etype = event.get("type")
            if etype == "session_id":
                self.session_id = event.get("content")
            elif etype == "token":
                content = event.get("content", "")
                if content:
                    yield content
            elif etype == "done" and event.get("session_id"):
                self.session_id = event["session_id"]
            elif etype == "error":
                raise RuntimeError(f"BotPlexus error: {event.get('content', 'unknown')}")

    def _stream_raw(self, question: str) -> Iterator[dict]:
        url = f"{self.base_url}/api/widget/stream"
        payload = {
            "project_id": self.project_id,
            "question": question,
            "session_id": self.session_id,
        }
        with httpx.stream(
            "POST",
            url,
            json=payload,
            timeout=self._timeout,
            headers={"Content-Type": "application/json"},
        ) as response:
            response.raise_for_status()
            buffer = ""
            for chunk in response.iter_text():
                buffer += chunk
                lines = buffer.split("\n")
                buffer = lines[-1]
                for line in lines[:-1]:
                    if line.startswith("data: "):
                        raw = line[6:].strip()
                        if not raw:
                            continue
                        try:
                            yield json.loads(raw)
                        except json.JSONDecodeError:
                            pass


class AsyncBotPlexus:
    """Async BotPlexus client (requires an async runtime, e.g. asyncio or anyio)."""

    def __init__(
        self,
        project_id: str,
        base_url: str,
        *,
        session_id: Optional[str] = None,
        timeout: float = 30.0,
    ) -> None:
        self.project_id = project_id
        self.base_url = base_url.rstrip("/")
        self.session_id = session_id
        self._timeout = timeout

    @property
    def current_session_id(self) -> Optional[str]:
        return self.session_id

    def reset_session(self) -> None:
        self.session_id = None

    async def ask(self, question: str) -> AskResult:
        """Ask a question and wait for the full answer."""
        result = AskResult(answer="")
        async for event in self._stream_raw(question):
            etype = event.get("type")
            if etype == "session_id":
                self.session_id = event.get("content")
                result.session_id = self.session_id
            elif etype == "token":
                result.answer += event.get("content", "")
            elif etype == "message_id":
                result.message_id = event.get("content")
            elif etype == "done":
                result.low_confidence = event.get("low_confidence", False)
                result.suggested_topics = event.get("suggested_topics") or []
                result.action_taken = event.get("action_taken")
                if event.get("session_id"):
                    self.session_id = event["session_id"]
                    result.session_id = self.session_id
            elif etype == "error":
                raise RuntimeError(f"BotPlexus error: {event.get('content', 'unknown')}")
        return result

    async def stream(self, question: str) -> AsyncIterator[str]:
        """Yield text tokens as they arrive."""
        async for event in self._stream_raw(question):
            etype = event.get("type")
            if etype == "session_id":
                self.session_id = event.get("content")
            elif etype == "token":
                content = event.get("content", "")
                if content:
                    yield content
            elif etype == "done" and event.get("session_id"):
                self.session_id = event["session_id"]
            elif etype == "error":
                raise RuntimeError(f"BotPlexus error: {event.get('content', 'unknown')}")

    async def _stream_raw(self, question: str) -> AsyncIterator[dict]:
        url = f"{self.base_url}/api/widget/stream"
        payload = {
            "project_id": self.project_id,
            "question": question,
            "session_id": self.session_id,
        }
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            async with client.stream(
                "POST",
                url,
                json=payload,
                headers={"Content-Type": "application/json"},
            ) as response:
                response.raise_for_status()
                buffer = ""
                async for chunk in response.aiter_text():
                    buffer += chunk
                    lines = buffer.split("\n")
                    buffer = lines[-1]
                    for line in lines[:-1]:
                        if line.startswith("data: "):
                            raw = line[6:].strip()
                            if not raw:
                                continue
                            try:
                                yield json.loads(raw)
                            except json.JSONDecodeError:
                                pass
