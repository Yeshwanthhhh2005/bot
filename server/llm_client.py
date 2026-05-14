"""
LLM client abstraction for agentic bots.

Supports OpenAI (gpt-4o, gpt-4o-mini) and Anthropic (claude-*).

Both clients expose:
  stream_turn(messages, openai_tools, model, system_prompt)
    → AsyncIterator yielding normalized events:
        {"type": "text",           "content": str}
        {"type": "tool_call_accum","index": int, "id": str, "name": str, "arguments_delta": str}
        {"type": "usage",          "prompt_tokens": int, "completion_tokens": int}

  summarize(text, model) → str

Messages are always kept in OpenAI format internally.  AnthropicClient converts
them at call time — no conversion is stored back.
"""
from __future__ import annotations

import json
import logging
import threading
from typing import AsyncIterator

logger = logging.getLogger(__name__)

# ── Constants ──────────────────────────────────────────────────────────────────

ANTHROPIC_MODELS = frozenset({
    "claude-haiku-4-5",
    "claude-haiku-4-5-20251001",
    "claude-sonnet-4-6",
    "claude-opus-4-7",
})

OPENAI_MODELS = frozenset({
    "gpt-4o",
    "gpt-4o-mini",
})

# Max output tokens for summary calls
_SUMMARY_MAX_TOKENS = 500
_ANTHROPIC_MAX_TOKENS = 4096  # required by Anthropic API

# Default request timeout (seconds). Override via Settings.openai_timeout.
# The SDK default is 600s, which is far too long for an interactive turn —
# a hung upstream would hold a DB pool slot and worker for ten minutes.
_DEFAULT_REQUEST_TIMEOUT = 60.0
_DEFAULT_MAX_RETRIES = 2

# Module-level singletons so we don't pay the httpx pool setup cost on every
# turn. Keyed by api_key; safe because keys are tenant-agnostic in this app.
_openai_clients: dict[str, "OpenAIClient"] = {}
_anthropic_clients: dict[str, "AnthropicClient"] = {}
_clients_lock = threading.Lock()


# ── OpenAI client ──────────────────────────────────────────────────────────────

class OpenAIClient:
    def __init__(
        self,
        api_key: str,
        *,
        timeout: float = _DEFAULT_REQUEST_TIMEOUT,
        max_retries: int = _DEFAULT_MAX_RETRIES,
    ) -> None:
        from openai import AsyncOpenAI
        # Explicit timeout/max_retries override the SDK's 600s/2 defaults.
        self._client = AsyncOpenAI(
            api_key=api_key,
            timeout=timeout,
            max_retries=max_retries,
        )

    async def stream_turn(
        self,
        messages: list[dict],
        openai_tools: list[dict],
        model: str,
        max_tokens: int | None = None,
    ) -> AsyncIterator[dict]:
        stream = await self._client.chat.completions.create(
            model=model,
            messages=messages,
            tools=openai_tools,
            tool_choice="auto",
            parallel_tool_calls=False,
            stream=True,
            stream_options={"include_usage": True},
            **({"max_tokens": max_tokens} if max_tokens else {}),
        )
        async for chunk in stream:
            if chunk.usage:
                # Extract cached_tokens from prompt_tokens_details (OpenAI auto-cache)
                cached = 0
                details = getattr(chunk.usage, "prompt_tokens_details", None)
                if details:
                    cached = getattr(details, "cached_tokens", 0) or 0
                yield {
                    "type": "usage",
                    "prompt_tokens": chunk.usage.prompt_tokens or 0,
                    "completion_tokens": chunk.usage.completion_tokens or 0,
                    "cached_tokens": cached,
                }
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta and delta.content:
                yield {"type": "text", "content": delta.content}
            if delta and delta.tool_calls:
                for tc_delta in delta.tool_calls:
                    yield {
                        "type": "tool_call_accum",
                        "index": tc_delta.index,
                        "id": tc_delta.id or "",
                        "name": (tc_delta.function.name or "") if tc_delta.function else "",
                        "arguments_delta": (tc_delta.function.arguments or "") if tc_delta.function else "",
                    }

    async def summarize(self, text: str, model: str) -> str:
        resp = await self._client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Summarize this conversation in 2-3 paragraphs, preserving all "
                        "important facts, decisions, and context so it can continue naturally."
                    ),
                },
                {"role": "user", "content": text},
            ],
            max_tokens=_SUMMARY_MAX_TOKENS,
            temperature=0.0,
        )
        return (resp.choices[0].message.content or "").strip()


# ── Anthropic message conversion ───────────────────────────────────────────────

def _to_anthropic_messages(openai_messages: list[dict]) -> tuple[str, list[dict]]:
    """
    Convert OpenAI-format messages to Anthropic format.

    Returns (system_prompt_str, anthropic_messages_list).

    Key differences handled:
    - system messages → extracted into system param (cannot be in messages list)
    - assistant tool_calls → content blocks of type "tool_use"
    - tool role messages → user message with "tool_result" content blocks
    - consecutive tool result messages → merged into one user message
    """
    system_parts: list[str] = []
    anthropic: list[dict] = []

    for msg in openai_messages:
        role = msg.get("role", "")

        if role == "system":
            content = msg.get("content") or ""
            if content:
                system_parts.append(content)
            continue

        if role == "assistant":
            content_blocks: list[dict] = []
            text = msg.get("content") or ""
            if text:
                content_blocks.append({"type": "text", "text": text})
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                content_blocks.append({
                    "type": "tool_use",
                    "id": tc.get("id", ""),
                    "name": fn.get("name", ""),
                    "input": args,
                })
            if content_blocks:
                anthropic.append({"role": "assistant", "content": content_blocks})
            continue

        if role == "tool":
            tool_result_block = {
                "type": "tool_result",
                "tool_use_id": msg.get("tool_call_id", ""),
                "content": msg.get("content") or "",
            }
            # Merge consecutive tool results into a single user message
            if anthropic and anthropic[-1]["role"] == "user":
                last = anthropic[-1]["content"]
                if isinstance(last, list) and last and last[0].get("type") == "tool_result":
                    last.append(tool_result_block)
                    continue
            anthropic.append({"role": "user", "content": [tool_result_block]})
            continue

        if role == "user":
            text = msg.get("content") or ""
            # Don't merge with a prior tool-result user message — keep them separate
            # so the conversation structure stays clean.
            anthropic.append({"role": "user", "content": text})
            continue

    system_prompt = "\n\n".join(system_parts)
    return system_prompt, anthropic


def _to_anthropic_tools(openai_tools: list[dict]) -> list[dict]:
    """Convert OpenAI tool definitions to Anthropic format (parameters → input_schema)."""
    result: list[dict] = []
    for tool in openai_tools:
        fn = tool.get("function") or {}
        result.append({
            "name": fn.get("name", ""),
            "description": fn.get("description", ""),
            "input_schema": fn.get("parameters") or {"type": "object", "properties": {}},
        })
    return result


# ── Anthropic client ───────────────────────────────────────────────────────────

class AnthropicClient:
    def __init__(
        self,
        api_key: str,
        *,
        timeout: float = _DEFAULT_REQUEST_TIMEOUT,
        max_retries: int = _DEFAULT_MAX_RETRIES,
    ) -> None:
        import anthropic as _anthropic
        self._client = _anthropic.AsyncAnthropic(
            api_key=api_key,
            timeout=timeout,
            max_retries=max_retries,
        )

    async def stream_turn(
        self,
        messages: list[dict],
        openai_tools: list[dict],
        model: str,
    ) -> AsyncIterator[dict]:
        system_prompt, anthropic_messages = _to_anthropic_messages(messages)
        anthropic_tools = _to_anthropic_tools(openai_tools)

        # Anthropic requires alternating user/assistant — ensure we don't start with assistant
        if anthropic_messages and anthropic_messages[0]["role"] == "assistant":
            anthropic_messages.insert(0, {"role": "user", "content": "[conversation resumed]"})

        kwargs: dict = {
            "model": model,
            "messages": anthropic_messages,
            "tools": anthropic_tools,
            "tool_choice": {"type": "auto"},
            "max_tokens": _ANTHROPIC_MAX_TOKENS,
        }

        # Prompt caching: mark system prompt and last tool as ephemeral cache blocks.
        # After the first call, Anthropic re-uses these at ~10% of normal input cost.
        # Requires ≥1024 tokens per block to be eligible; harmless if not met.
        if system_prompt:
            kwargs["system"] = [
                {"type": "text", "text": system_prompt, "cache_control": {"type": "ephemeral"}}
            ]
        if anthropic_tools:
            anthropic_tools[-1] = {**anthropic_tools[-1], "cache_control": {"type": "ephemeral"}}

        # Index counter for tool_use blocks (Anthropic doesn't have numeric indexes)
        tool_use_index: dict[str, int] = {}
        next_index = 0

        async with self._client.messages.stream(**kwargs) as stream:
            async for event in stream:
                event_type = event.type

                if event_type == "content_block_start":
                    block = event.content_block
                    if block.type == "tool_use":
                        tool_use_index[block.id] = next_index
                        next_index += 1
                        yield {
                            "type": "tool_call_accum",
                            "index": tool_use_index[block.id],
                            "id": block.id,
                            "name": block.name,
                            "arguments_delta": "",
                        }

                elif event_type == "content_block_delta":
                    delta = event.delta
                    if delta.type == "text_delta":
                        yield {"type": "text", "content": delta.text}
                    elif delta.type == "input_json_delta":
                        # We need the block index — look up by position via content_block_index
                        block_idx = event.index
                        # Find which tool_use_id corresponds to this block index
                        # (Anthropic uses content block index, not tool_use id here)
                        # We map via a reverse lookup on tool_use_index values
                        matching_id = next(
                            (tid for tid, tidx in tool_use_index.items() if tidx == block_idx),
                            None,
                        )
                        if matching_id is not None:
                            yield {
                                "type": "tool_call_accum",
                                "index": tool_use_index[matching_id],
                                "id": matching_id,
                                "name": "",
                                "arguments_delta": delta.partial_json,
                            }

                elif event_type == "message_delta":
                    usage = getattr(event, "usage", None)
                    if usage:
                        yield {
                            "type": "usage",
                            "prompt_tokens": 0,
                            "completion_tokens": getattr(usage, "output_tokens", 0) or 0,
                            "cached_tokens": 0,
                            "cache_creation_tokens": 0,
                        }

            # Final message has the authoritative input token counts including cache stats
            try:
                msg = await stream.get_final_message()
                if msg.usage:
                    yield {
                        "type": "usage",
                        "prompt_tokens": msg.usage.input_tokens or 0,
                        "completion_tokens": 0,
                        # cache_read_input_tokens: tokens served from cache (cheap)
                        "cached_tokens": getattr(msg.usage, "cache_read_input_tokens", 0) or 0,
                        # cache_creation_tokens: tokens written into cache (slightly more expensive)
                        "cache_creation_tokens": getattr(msg.usage, "cache_creation_input_tokens", 0) or 0,
                    }
            except Exception:
                pass

    async def summarize(self, text: str, model: str) -> str:
        resp = await self._client.messages.create(
            model=model,
            system=(
                "Summarize this conversation in 2-3 paragraphs, preserving all "
                "important facts, decisions, and context so it can continue naturally."
            ),
            messages=[{"role": "user", "content": text}],
            max_tokens=_SUMMARY_MAX_TOKENS,
        )
        for block in resp.content:
            if hasattr(block, "text"):
                return block.text.strip()
        return ""


# ── Factory ────────────────────────────────────────────────────────────────────

def make_llm_client(model: str, settings) -> OpenAIClient | AnthropicClient:
    """
    Return a cached LLM client for *model*.

    Clients are cached per-API-key so we don't pay httpx pool setup on every
    turn. Timeouts come from ``settings.openai_timeout`` (defaults to 60s).
    """
    timeout = float(getattr(settings, "openai_timeout", _DEFAULT_REQUEST_TIMEOUT) or _DEFAULT_REQUEST_TIMEOUT)

    if model in ANTHROPIC_MODELS:
        api_key = (settings.anthropic_api_key or "").strip()
        if not api_key:
            raise ValueError(
                f"ANTHROPIC_API_KEY is not set in .env — required for model {model!r}"
            )
        with _clients_lock:
            client = _anthropic_clients.get(api_key)
            if client is None:
                client = AnthropicClient(api_key=api_key, timeout=timeout)
                _anthropic_clients[api_key] = client
            return client

    api_key = (settings.openai_api_key or "").strip()
    if not api_key:
        # Mirror the Anthropic branch above: refuse to build a client with an
        # empty key, which would otherwise cache under "" and return 401s on
        # every request without an obvious cause.
        raise ValueError(
            f"OPENAI_API_KEY is not set in .env — required for model {model!r}"
        )
    with _clients_lock:
        client = _openai_clients.get(api_key)
        if client is None:
            client = OpenAIClient(api_key=api_key, timeout=timeout)
            _openai_clients[api_key] = client
        return client
