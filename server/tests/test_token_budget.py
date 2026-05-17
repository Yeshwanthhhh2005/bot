"""
Tests for tiktoken-based token budget enforcement in server/channels/agentic_loop.py.

Coverage:
  _count_tokens:
    - empty inputs return 0
    - positive for non-empty content
    - tool definitions add tokens
    - 110k-word message exceeds _TOKEN_BUDGET

  _enforce_token_budget:
    - 110k-token array is summarised and returns under budget  (core spec requirement)
    - system messages are preserved through summarisation
    - dropped=False when summary alone fits under budget
    - tool messages dropped and dropped=True when summary is still huge

  _run_loop integration:
    - history_truncated analytics event fired when tool messages are dropped
    - input_tokens emitted in tool_executed analytics event
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import pytest

import server.channels.agentic_loop as al
from server.channels.agentic_loop import (
    _TOKEN_BUDGET,
    _count_tokens,
    _enforce_token_budget,
)

_PID = UUID("00000000-0000-0000-0000-000000000001")


# ── Helpers shared with test_agentic_loop.py ──────────────────────────────────

def _text_chunk(content: str):
    chunk = MagicMock()
    chunk.choices = [MagicMock()]
    chunk.choices[0].delta = MagicMock()
    chunk.choices[0].delta.content = content
    chunk.choices[0].delta.tool_calls = None
    return chunk


def _empty_chunk():
    chunk = MagicMock()
    chunk.choices = []
    return chunk


async def _as_async_gen(*items):
    for item in items:
        yield item


def _summarize_client(summary_text: str = "Brief prior-conversation summary."):
    """
    LLM client mock with both APIs:
      - chat.completions.create (legacy direct call)
      - summarize(text, model) — used by the post-hardening LLM client wrapper
    """
    client = AsyncMock()
    resp = MagicMock()
    resp.choices = [MagicMock()]
    resp.choices[0].message.content = summary_text
    client.chat.completions.create = AsyncMock(return_value=resp)
    client.summarize = AsyncMock(return_value=summary_text)
    return client


# ═══════════════════════════════════════════════════════════════════════════════
# 1. _count_tokens
# ═══════════════════════════════════════════════════════════════════════════════

class TestCountTokens:
    def test_empty_inputs_return_zero(self):
        assert _count_tokens([], []) == 0

    def test_non_empty_content_returns_positive(self):
        assert _count_tokens([{"role": "user", "content": "hello world"}], []) > 0

    def test_tool_definitions_increase_count(self):
        tool = {
            "type": "function",
            "function": {"name": "search", "description": "search docs", "parameters": {}},
        }
        assert _count_tokens([], [tool]) > _count_tokens([], [])

    def test_large_message_exceeds_budget(self):
        big = "word " * 110_000  # each "word " is 1 token → ~110k tokens
        assert _count_tokens([{"role": "user", "content": big}], []) > _TOKEN_BUDGET

    def test_assistant_tool_calls_counted(self):
        msg = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"function": {"name": "rag_search", "arguments": '{"query":"x"}'}}
            ],
        }
        assert _count_tokens([msg], []) > 0

    def test_multiple_messages_sum(self):
        msgs = [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
        ]
        assert _count_tokens(msgs, []) > _count_tokens([msgs[0]], [])


# ═══════════════════════════════════════════════════════════════════════════════
# 2. _enforce_token_budget
# ═══════════════════════════════════════════════════════════════════════════════

class TestEnforceTokenBudget:
    @pytest.mark.asyncio
    async def test_110k_token_array_reduced_below_budget(self):
        """Core spec: a 110k-token message array is compressed to < _TOKEN_BUDGET."""
        big = "word " * 110_000  # each "word " is 1 token → ~110k tokens
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": big},
        ]
        assert _count_tokens(messages, []) > _TOKEN_BUDGET

        client = _summarize_client()
        result, _ = await _enforce_token_budget(messages, [], client, _PID)

        assert _count_tokens(result, []) < _TOKEN_BUDGET
        client.summarize.assert_called_once()

    @pytest.mark.asyncio
    async def test_system_messages_preserved_after_summarisation(self):
        """System messages survive the summarisation step."""
        big = "word " * 110_000
        messages = [
            {"role": "system", "content": "System prompt."},
            {"role": "user", "content": big},
        ]
        client = _summarize_client()
        result, _ = await _enforce_token_budget(messages, [], client, _PID)

        assert any(m.get("role") == "system" for m in result)

    @pytest.mark.asyncio
    async def test_dropped_false_when_summary_fits(self):
        """dropped=False when summarisation alone brings the context under budget."""
        big = "word " * 55_000
        messages = [{"role": "user", "content": big}]
        client = _summarize_client("Short summary.")
        _, dropped = await _enforce_token_budget(messages, [], client, _PID)
        assert dropped is False

    @pytest.mark.asyncio
    async def test_tool_messages_dropped_when_summary_still_huge(self):
        """
        When the summary is still huge, tool messages are dropped
        and dropped=True is returned.
        """
        huge = "word " * 110_000  # ~110k tokens — still over budget after summarisation
        client = _summarize_client(huge)  # summary stays huge → triggers drop path

        messages = [
            {"role": "user", "content": "hi"},
            {"role": "tool", "tool_call_id": "tc1", "content": "result data"},
            {"role": "tool", "tool_call_id": "tc2", "content": "result data"},
        ]
        _, dropped = await _enforce_token_budget(messages, [], client, _PID)
        assert dropped is True

    @pytest.mark.asyncio
    async def test_no_tool_messages_left_loop_exits_cleanly(self):
        """
        If there are no tool messages to drop and still over budget,
        the function exits without infinite-looping.
        """
        huge = "word " * 55_000
        client = _summarize_client(huge)

        messages = [{"role": "user", "content": "hi"}]  # no tool messages
        result, dropped = await _enforce_token_budget(messages, [], client, _PID)
        assert isinstance(result, list)
        assert dropped is False


# ═══════════════════════════════════════════════════════════════════════════════
# 3. _run_loop integration
# ═══════════════════════════════════════════════════════════════════════════════

class TestRunLoopTokenBudget:
    @pytest.mark.asyncio
    async def test_history_truncated_logged_when_messages_dropped(self):
        """
        When _enforce_token_budget signals dropped=True, _run_loop fires
        a history_truncated analytics event containing project_id.
        """
        logged: list[tuple] = []

        async def _noop(*_a, **_kw) -> None:
            pass

        # Fake enforcement: strip tool messages and signal dropped=True
        async def _fake_enforce(messages, _tools, _client, _project_id, model=None):
            trimmed = [m for m in messages if m.get("role") != "tool"]
            return trimmed, True

        # _count_tokens returns > budget on first call, < budget after enforcement
        call_num = [0]
        def _fake_count(_msgs, _tools):
            call_num[0] += 1
            return 200_000 if call_num[0] == 1 else 50_000

        # Streaming final-text answer (no tool calls)
        stream = _as_async_gen(_text_chunk("done"), _empty_chunk())
        mock_stream = MagicMock(__aiter__=lambda s: stream.__aiter__())
        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(return_value=mock_stream)

        with (
            patch.object(al, "_count_tokens", side_effect=_fake_count),
            patch.object(al, "_enforce_token_budget", side_effect=_fake_enforce),
            patch("server.analytics.log_event", side_effect=lambda *a: logged.append(a)),
        ):
            await al._run_loop(
                messages=[
                    {"role": "user", "content": "hello"},
                    {"role": "tool", "tool_call_id": "tc1", "content": "result"},
                ],
                openai_tools=[],
                tool_rows={},
                project_id=_PID,
                conversation_id=None,
                pool=MagicMock(),
                emit=_noop,
                llm_client=mock_client,
                fallback="fallback",
            )

        truncated = [e for e in logged if e[0] == "history_truncated"]
        assert len(truncated) == 1
        assert truncated[0][1]["project_id"] == str(_PID)
        assert truncated[0][1]["tokens_before"] == 200_000

    @pytest.mark.asyncio
    async def test_input_tokens_emitted_in_tool_executed_event(self):
        """
        The tool_executed analytics event includes input_tokens from the
        token count computed at the start of the iteration.
        """
        logged: list[tuple] = []

        async def _noop(*_a, **_kw) -> None:
            pass

        def _fake_count(_msgs, _tools):
            return 42_000  # stable, under budget

        # First OpenAI call: tool call for rag_search
        tc_delta = MagicMock()
        tc_delta.index = 0
        tc_delta.id = "call_tok1"
        tc_delta.function = MagicMock()
        tc_delta.function.name = "rag_search"
        tc_delta.function.arguments = '{"query":"x"}'

        tc_chunk = MagicMock()
        tc_chunk.choices = [MagicMock()]
        tc_chunk.choices[0].delta = MagicMock()
        tc_chunk.choices[0].delta.content = None
        tc_chunk.choices[0].delta.tool_calls = [tc_delta]

        # Second call: final text answer
        first_stream = _as_async_gen(tc_chunk, _empty_chunk())
        second_stream = _as_async_gen(_text_chunk("answer"), _empty_chunk())

        mock_client = MagicMock()
        mock_client.chat.completions.create = AsyncMock(side_effect=[
            MagicMock(__aiter__=lambda s: first_stream.__aiter__()),
            MagicMock(__aiter__=lambda s: second_stream.__aiter__()),
        ])

        exec_result = MagicMock()
        exec_result.status = "ok"
        exec_result.latency_ms = 5
        exec_result.error = None
        exec_result.to_dict.return_value = {"status": "ok", "body": {}}

        rag_row = {
            "id": None,
            "name": "rag_search",
            "kind": "builtin",
            "spec": {"name": "rag_search"},
            "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}},
            "requires_confirmation": False,
        }

        with (
            patch.object(al, "_count_tokens", side_effect=_fake_count),
            patch("server.tools.executor.execute_tool",
                  new_callable=AsyncMock, return_value=exec_result),
            patch("server.analytics.log_event", side_effect=lambda *a: logged.append(a)),
        ):
            await al._run_loop(
                messages=[{"role": "user", "content": "hi"}],
                openai_tools=[],
                tool_rows={"rag_search": rag_row},
                project_id=_PID,
                conversation_id=None,
                pool=MagicMock(),
                emit=_noop,
                llm_client=mock_client,
                fallback="fallback",
            )

        executed = [e for e in logged if e[0] == "tool_executed"]
        assert executed, "Expected a tool_executed analytics event"
        assert executed[0][1]["input_tokens"] == 42_000
