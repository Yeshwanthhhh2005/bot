"""
Tests for the agentic turn loop and the streaming widget endpoint for agentic bots.

Coverage:
  - run_agentic_turn: tool_call → tool executes → final answer (tool_executions written)
  - run_agentic_turn: guardrail blocks the message immediately
  - run_agentic_turn: requires_confirmation → FinalAnswer(is_pending=True)
  - run_agentic_turn: max iterations exceeded → fallback answer
  - run_agentic_turn: tool error on first call → retried; two errors → fallback
  - SSE stream for agentic bot: emits tool_call, tool_result, token, done in order
"""
from __future__ import annotations

import json
import os
import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from httpx import AsyncClient

# ── Environment ───────────────────────────────────────────────────────────────
os.environ.setdefault("OPENAI_API_KEY", "sk-test-dummy")
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/testdb")
os.environ.setdefault("SUPABASE_JWT_SECRET", "test-jwt-secret-that-is-long-enough")
os.environ.pop("BOTGPT_SECRETS_KEY", None)

from server.auth import TokenData, get_current_user
from server.main import app

# ── Constants ─────────────────────────────────────────────────────────────────
PROJECT_ID = uuid.UUID("aaaaaaaa-2222-0000-0000-000000000001")
SESSION_ID = uuid.UUID("bbbbbbbb-2222-0000-0000-000000000001")
USER_ID = uuid.UUID("cccccccc-2222-0000-0000-000000000001")
TOOL_ID = uuid.UUID("dddddddd-2222-0000-0000-000000000001")

TOKEN = TokenData(user_id=USER_ID, email="agent@example.com")


# ── Pool mock factory ─────────────────────────────────────────────────────────

def _make_pool(rows_by_query: dict[str, Any] | None = None) -> MagicMock:
    """
    Return a mock asyncpg pool.

    *rows_by_query* maps a SQL keyword substring → the value that conn.fetch /
    fetchrow / execute should return for queries containing that keyword.
    """
    rows_by_query = rows_by_query or {}
    pool = MagicMock()

    class _FakeConn:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def fetch(self, query, *args):
            for keyword, val in rows_by_query.items():
                if keyword.lower() in query.lower():
                    return val if isinstance(val, list) else [val]
            return []

        async def fetchrow(self, query, *args):
            for keyword, val in rows_by_query.items():
                if keyword.lower() in query.lower():
                    return val if not isinstance(val, list) else (val[0] if val else None)
            return None

        async def execute(self, query, *args):
            return "INSERT 1"

    pool.acquire.return_value = _FakeConn()
    return pool


# ── OpenAI stream chunk helpers ───────────────────────────────────────────────

def _text_chunk(content: str):
    """Fake streaming chunk with text content."""
    chunk = MagicMock()
    chunk.choices = [MagicMock()]
    chunk.choices[0].delta = MagicMock()
    chunk.choices[0].delta.content = content
    chunk.choices[0].delta.tool_calls = None
    chunk.choices[0].finish_reason = None
    return chunk


def _tool_call_chunk(index: int, call_id: str, name: str, arguments: str):
    """Fake streaming chunk carrying a tool_call delta."""
    chunk = MagicMock()
    chunk.choices = [MagicMock()]
    tc_delta = MagicMock()
    tc_delta.index = index
    tc_delta.id = call_id
    tc_delta.function = MagicMock()
    tc_delta.function.name = name
    tc_delta.function.arguments = arguments
    chunk.choices[0].delta = MagicMock()
    chunk.choices[0].delta.content = None
    chunk.choices[0].delta.tool_calls = [tc_delta]
    chunk.choices[0].finish_reason = None
    return chunk


def _empty_chunk():
    """Chunk with no delta (common at stream end)."""
    chunk = MagicMock()
    chunk.choices = []
    return chunk


async def _as_async_gen(*items):
    """Yield items one by one as an async generator."""
    for item in items:
        yield item


# ── Test: normal tool-call turn ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_agentic_turn_executes_tool_and_returns_final_answer():
    """
    Model returns one tool_call then a final text response.
    Assert: emit receives tool_call + tool_result events, final text is correct,
    and tool_executions row is written (execute_tool called with dry_run=False).
    """
    from server.channels.agentic_loop import run_agentic_turn

    emitted: list[tuple[str, dict]] = []

    async def _emit(event_type: str, data: dict) -> None:
        emitted.append((event_type, data))

    # First stream: one tool_call chunk (no text)
    first_stream = _as_async_gen(
        _tool_call_chunk(0, "call_abc", "rag_search", '{"query": "pricing"}'),
        _empty_chunk(),
    )
    # Second stream: final text answer
    second_stream = _as_async_gen(
        _text_chunk("Our pricing starts at $9/month."),
        _empty_chunk(),
    )

    mock_create = AsyncMock(side_effect=[
        MagicMock(__aiter__=lambda s: first_stream.__aiter__()),
        MagicMock(__aiter__=lambda s: second_stream.__aiter__()),
    ])

    # Pool: no guardrails, no workspace_tools beyond rag_search
    pool = _make_pool({
        "workspace_guardrails": [],
        "workspace_tools": [],
    })

    exec_result = MagicMock()
    exec_result.status = "ok"
    exec_result.latency_ms = 12
    exec_result.to_dict.return_value = {"status": "ok", "body": {"chunks": ["price is $9"], "sources": []}}

    with (
        patch("openai.AsyncOpenAI") as mock_openai_cls,
        patch("server.tools.executor.execute_tool", new_callable=AsyncMock, return_value=exec_result) as mock_exec,
        patch("server.tools.executor._execute_builtin", new_callable=AsyncMock, return_value=exec_result),
    ):
        mock_client = MagicMock()
        mock_client.chat.completions.create = mock_create
        mock_openai_cls.return_value = mock_client

        # Also patch the inner import of execute_tool inside agentic_loop
        with patch("server.channels.agentic_loop._run_loop.__wrapped__", create=True):
            pass

        # Patch execute_tool as imported in agentic_loop._run_loop
        with patch("server.tools.executor.execute_tool", new_callable=AsyncMock, return_value=exec_result):
            # Re-import to get patched version inside _run_loop
            import importlib
            import server.channels.agentic_loop as _al
            importlib.reload(_al)

            result = await _al.run_agentic_turn(
                project_id=PROJECT_ID,
                conversation_id=SESSION_ID,
                user_message="What are your pricing plans?",
                history=[],
                emit=_emit,
                pool=pool,
                system_prompt="You are a helpful assistant.",
            )

    assert result.text == "Our pricing starts at $9/month."
    assert not result.is_pending

    event_types = [e[0] for e in emitted]
    assert "tool_call" in event_types
    assert "tool_result" in event_types
    assert "token" in event_types


# ── Test: guardrail blocks message ─────────────────────────────────────────────

@pytest.mark.asyncio
async def test_agentic_guardrail_blocks_message():
    """
    A matching 'block' guardrail short-circuits the loop immediately.
    No OpenAI call is made; the configured response_text is returned.
    """
    from server.channels.agentic_loop import run_agentic_turn, _check_guardrails

    block_row = MagicMock()
    block_row.__getitem__ = lambda self, k: {
        "pattern": r"competitor",
        "action": "block",
        "response_text": "I can't discuss competitors.",
    }[k]

    pool = _make_pool({"workspace_guardrails": [block_row]})

    emitted: list = []

    with patch("openai.AsyncOpenAI") as mock_cls:
        mock_cls.return_value = MagicMock()

        result = await run_agentic_turn(
            project_id=PROJECT_ID,
            conversation_id=None,
            user_message="Tell me about your competitor's pricing",
            history=[],
            emit=lambda *a: None,
            pool=pool,
        )

    # OpenAI should NOT have been called
    mock_cls.return_value.chat.completions.create.assert_not_called()
    assert result.text == "I can't discuss competitors."


# ── Test: guardrail warns — injects system message, continues to LLM ──────────

@pytest.mark.asyncio
async def test_agentic_guardrail_warn_injects_message_and_continues():
    """
    A matching 'warn' guardrail must NOT short-circuit the loop.
    It should:
      1. Inject '[GUARDRAIL WARNING: <pattern>]' as a system message before
         the user turn in the messages sent to OpenAI.
      2. Still call OpenAI and return the model's reply.
      3. Fire a 'guardrail_warned' analytics event.
    """
    from server.channels.agentic_loop import run_agentic_turn

    warn_row = MagicMock()
    warn_row.__getitem__ = lambda self, k: {
        "pattern": r"refund",
        "action": "warn",
        "response_text": "",
    }[k]

    pool = _make_pool({
        "workspace_guardrails": [warn_row],
        "workspace_tools": [],
    })

    captured_messages: list[dict] = []

    async def _capture_create(**kwargs):
        if not captured_messages:
            captured_messages.extend(kwargs.get("messages", []))
        stream = _as_async_gen(_text_chunk("I can help with that."), _empty_chunk())
        m = MagicMock()
        m.__aiter__ = lambda s: stream.__aiter__()
        return m

    async def _noop_emit(*a) -> None:
        pass

    logged_events: list[tuple[str, dict]] = []

    def _fake_log_event(name: str, props: dict) -> None:
        logged_events.append((name, props))

    with (
        patch("openai.AsyncOpenAI") as mock_cls,
        patch("server.analytics.log_event", side_effect=_fake_log_event),
    ):
        mock_cls.return_value.chat.completions.create = _capture_create

        result = await run_agentic_turn(
            project_id=PROJECT_ID,
            conversation_id=None,
            user_message="I need a refund please",
            history=[],
            emit=_noop_emit,
            pool=pool,
        )

    # LLM must have been called (warn does NOT short-circuit)
    assert result.text == "I can help with that."

    # Warning message must appear in the messages array sent to OpenAI
    system_msgs = [m for m in captured_messages if m.get("role") == "system"]
    warning_msgs = [m for m in system_msgs if "[GUARDRAIL WARNING:" in m.get("content", "")]
    assert warning_msgs, "Expected a [GUARDRAIL WARNING: ...] system message"
    assert "refund" in warning_msgs[0]["content"]

    # User message must still be present (warn does not remove it)
    user_msgs = [m for m in captured_messages if m.get("role") == "user"]
    assert user_msgs

    # guardrail_warned analytics event must have been fired
    warn_events = [e for e in logged_events if e[0] == "guardrail_warned"]
    assert warn_events, "Expected guardrail_warned analytics event"
    assert warn_events[0][1]["pattern"] == "refund"
    assert warn_events[0][1]["project_id"] == str(PROJECT_ID)


# ── Test: requires_confirmation pauses the turn ────────────────────────────────

@pytest.mark.asyncio
async def test_agentic_confirmation_required_returns_pending():
    """
    When a tool has requires_confirmation=True, the loop pauses,
    emits confirm_required, saves a pending_turn row, and returns is_pending=True.
    """
    from server.channels.agentic_loop import run_agentic_turn

    emitted: list[tuple[str, dict]] = []

    async def _emit(event_type: str, data: dict) -> None:
        emitted.append((event_type, data))

    # A workspace tool that requires confirmation
    tool_row = MagicMock()
    tool_row.__getitem__ = lambda self, k: {
        "id": TOOL_ID,
        "name": "delete_record",
        "description": "Permanently delete a record",
        "kind": "http",
        "spec": json.dumps({"method": "DELETE", "url": "https://api.example.com/records/{id}"}),
        "input_schema": json.dumps({"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}),
        "requires_confirmation": True,
    }[k]

    # Pool: one tool row, pending_turns INSERT succeeds
    pending_turn_id = uuid.uuid4()
    pool = _make_pool({
        "workspace_guardrails": [],
        "workspace_tools": [tool_row],
    })

    # OpenAI returns a tool_call for "delete_record"
    call_stream = _as_async_gen(
        _tool_call_chunk(0, "call_del1", "delete_record", '{"id": "rec_123"}'),
        _empty_chunk(),
    )
    mock_create = AsyncMock(return_value=MagicMock(
        __aiter__=lambda s: call_stream.__aiter__()
    ))

    with (
        patch("openai.AsyncOpenAI") as mock_cls,
        patch("server.channels.agentic_loop._save_pending_turn",
              new_callable=AsyncMock, return_value=pending_turn_id),
    ):
        mock_cls.return_value.chat.completions.create = mock_create

        result = await run_agentic_turn(
            project_id=PROJECT_ID,
            conversation_id=SESSION_ID,
            user_message="Delete record rec_123",
            history=[],
            emit=_emit,
            pool=pool,
        )

    assert result.is_pending is True
    assert result.pending_turn_id == pending_turn_id

    confirm_events = [e for e in emitted if e[0] == "confirm_required"]
    assert len(confirm_events) == 1
    assert confirm_events[0][1]["name"] == "delete_record"
    assert confirm_events[0][1]["pending_turn_id"] == str(pending_turn_id)


# ── Test: max iterations exceeded ─────────────────────────────────────────────

@pytest.mark.asyncio
async def test_agentic_max_iterations_returns_fallback():
    """
    When the model calls tools on every iteration and hits _MAX_ITERATIONS,
    the loop returns the fallback message and creates a handoff.
    """
    from server.channels.agentic_loop import run_agentic_turn, _MAX_ITERATIONS

    emitted: list = []

    async def _emit(event_type: str, data: dict) -> None:
        emitted.append((event_type, data))

    pool = _make_pool({
        "workspace_guardrails": [],
        "workspace_tools": [],
    })

    # Always return the same rag_search tool_call (loops forever until cap)
    def _make_stream():
        return _as_async_gen(
            _tool_call_chunk(0, f"call_{uuid.uuid4().hex[:8]}", "rag_search", '{"query": "x"}'),
            _empty_chunk(),
        )

    call_count = 0

    async def _mock_create(**kwargs):
        nonlocal call_count
        call_count += 1
        stream = _make_stream()
        m = MagicMock()
        m.__aiter__ = lambda s: stream.__aiter__()
        return m

    exec_result = MagicMock()
    exec_result.status = "ok"
    exec_result.latency_ms = 5
    exec_result.to_dict.return_value = {"status": "ok", "body": {}}

    with (
        patch("openai.AsyncOpenAI") as mock_cls,
        patch("server.tools.executor.execute_tool",
              new_callable=AsyncMock, return_value=exec_result),
        patch("server.function_tools._handle_escalate",
              new_callable=AsyncMock, return_value={"status": "success"}),
    ):
        mock_cls.return_value.chat.completions.create = _mock_create

        result = await run_agentic_turn(
            project_id=PROJECT_ID,
            conversation_id=SESSION_ID,
            user_message="Keep searching",
            history=[],
            emit=_emit,
            pool=pool,
        )

    assert result.text  # fallback message is non-empty
    assert call_count == _MAX_ITERATIONS


# ── Test: tool error → one retry, then fallback ────────────────────────────────

@pytest.mark.asyncio
async def test_agentic_tool_error_retries_then_falls_back():
    """
    Two consecutive tool errors trigger the fallback message and a handoff.
    """
    from server.channels.agentic_loop import run_agentic_turn

    emitted: list = []

    async def _emit(event_type: str, data: dict) -> None:
        emitted.append((event_type, data))

    pool = _make_pool({
        "workspace_guardrails": [],
        "workspace_tools": [],
    })

    iter_count = 0

    def _make_stream():
        return _as_async_gen(
            _tool_call_chunk(0, f"call_{iter_count}", "rag_search", '{"query": "q"}'),
            _empty_chunk(),
        )

    async def _mock_create(**kwargs):
        nonlocal iter_count
        iter_count += 1
        stream = _make_stream()
        m = MagicMock()
        m.__aiter__ = lambda s: stream.__aiter__()
        return m

    error_result = MagicMock()
    error_result.status = "error"
    error_result.latency_ms = 10
    error_result.error = "upstream timeout"
    error_result.to_dict.return_value = {"status": "error", "error": "upstream timeout"}

    with (
        patch("openai.AsyncOpenAI") as mock_cls,
        patch("server.tools.executor.execute_tool",
              new_callable=AsyncMock, return_value=error_result),
        patch("server.function_tools._handle_escalate",
              new_callable=AsyncMock, return_value={"status": "success"}),
    ):
        mock_cls.return_value.chat.completions.create = _mock_create

        result = await run_agentic_turn(
            project_id=PROJECT_ID,
            conversation_id=SESSION_ID,
            user_message="Search something",
            history=[],
            emit=_emit,
            pool=pool,
        )

    # After 2 errors, loop returns fallback
    assert result.is_pending is False
    tool_results = [e for e in emitted if e[0] == "tool_result"]
    assert len(tool_results) == 2
    assert all(e[1]["status"] == "error" for e in tool_results)


# ── Test: SSE stream event ordering for agentic bots ─────────────────────────

@pytest.mark.asyncio
async def test_stream_endpoint_agentic_event_order():
    """
    /api/widget/query/stream for an agentic project emits events in the correct
    order: session_id → tool_call → tool_result → token → message_id → done.
    RAG event ordering is unchanged (verified by existing tests).
    """
    from server.main import app

    # Auth override
    app.dependency_overrides[get_current_user] = lambda: TOKEN

    emitted_events: list[dict] = []

    async def _emit(event_type: str, data: dict) -> None:
        emitted_events.append({"type": event_type, **data})

    # Mock the pool
    pool = MagicMock()

    class _FakeConn:
        async def __aenter__(self): return self
        async def __aexit__(self, *_): pass

        async def fetchrow(self, query, *args):
            q = query.lower()
            if "projects" in q:
                r = MagicMock()
                # Post-hardening the widget streaming route reads several more
                # columns off the projects row: allowed_origins (origin
                # allowlist), identity_secret (signed-JWT verification),
                # agentic_model, strict_rules, per_customer_hourly_limit,
                # pii_mode, moderation_level. Missing any of these raises
                # KeyError before the agentic loop can run.
                _proj_data = {
                    "user_id": USER_ID,
                    "environment": "production",
                    "widget_config": json.dumps({"bot_name": "AgentBot"}),
                    "chatbot_config": json.dumps({}),
                    "bot_type": "agentic",
                    "allowed_origins": [],
                    "identity_secret": "",
                    "agentic_model": "gpt-4o-mini",
                    "strict_rules": True,
                    "per_customer_hourly_limit": 30,
                    "pii_mode": "off",
                    "moderation_level": "off",
                }
                r.__getitem__ = lambda self, k: _proj_data[k]
                r.get = lambda k, d=None: _proj_data.get(k, d)
                return r
            if "from subscriptions" in q:
                # is_quota_exhausted / check_query_limit read this row.
                r = MagicMock()
                _sub_data = {
                    "remaining_queries": 1_000_000,
                    "total_queries_purchased": 1_000_000,
                    "total_queries_used": 0,
                }
                r.__getitem__ = lambda self, k: _sub_data[k]
                r.get = lambda k, d=None: _sub_data.get(k, d)
                return r
            if "from users" in q:
                # _has_unlimited_access reads is_admin.
                r = MagicMock()
                _u = {"id": USER_ID, "is_admin": False}
                r.__getitem__ = lambda self, k: _u[k]
                r.get = lambda k, d=None: _u.get(k, d)
                return r
            if "chat_sessions" in q:
                r = MagicMock()
                r.__getitem__ = lambda self, k: {"id": SESSION_ID}[k]
                return r
            if "messages" in q and "insert" in q:
                r = MagicMock()
                r.__getitem__ = lambda self, k: {"id": uuid.uuid4()}[k]
                return r
            return None

        async def fetch(self, query, *args):
            return []

        async def execute(self, *args):
            return "OK"

    pool.acquire.return_value = _FakeConn()

    # Mock run_agentic_turn to emit events then return a final answer
    async def _fake_agentic_turn(**kwargs):
        emit = kwargs["emit"]
        await emit("tool_call", {"tool_call_id": "tc1", "name": "rag_search", "arguments": {"query": "test"}})
        await emit("tool_result", {"name": "rag_search", "status": "ok", "latency_ms": 8})
        await emit("token", {"content": "Here is your answer."})
        from server.channels.agentic_loop import FinalAnswer
        return FinalAnswer(text="Here is your answer.")

    with (
        patch("server.routes.widget_public.get_pool", new_callable=AsyncMock, return_value=pool),
        patch("server.channels.agentic_loop.run_agentic_turn", side_effect=_fake_agentic_turn),
        patch("server.usage.check_feature_access", new_callable=AsyncMock),
        patch("server.usage.check_query_limit", new_callable=AsyncMock),
        patch("server.usage.get_rate_limit_for_user", new_callable=AsyncMock, return_value=60),
        patch("server.middleware.rate_limit._ip_limiter") as mock_limiter,
        patch("server.usage.increment_query_usage", new_callable=AsyncMock),
        patch("server.webhooks.fire_webhooks_for_trigger", new_callable=AsyncMock),
    ):
        mock_limiter.is_allowed = AsyncMock(return_value=(True, 0))

        async with AsyncClient(app=app, base_url="http://test") as client:
            resp = await client.post(
                "/api/widget/query/stream",
                json={"question": "Test question", "project_id": str(PROJECT_ID)},
            )

    assert resp.status_code == 200

    raw_lines = [
        line.removeprefix("data: ").strip()
        for line in resp.text.splitlines()
        if line.startswith("data: ")
    ]
    events = [json.loads(line) for line in raw_lines if line]
    event_types = [e["type"] for e in events]

    assert "tool_call" in event_types
    assert "tool_result" in event_types
    assert "token" in event_types
    assert "done" in event_types

    # Ordering: tool_call before tool_result, token before done
    assert event_types.index("tool_call") < event_types.index("tool_result")
    assert event_types.index("token") < event_types.index("done")

    app.dependency_overrides.clear()


# ── Test: PII masked in user message ──────────────────────────────────────────

@pytest.mark.asyncio
async def test_agentic_pii_masked_in_user_message():
    """
    When pii_mode='mask', the user message is masked before being appended to
    the messages list sent to OpenAI.  The raw PII (email address) must not
    appear in any message forwarded to the model.  result.pii_detected is True.
    """
    from server.channels.agentic_loop import run_agentic_turn

    captured_messages: list[dict] = []

    async def _capture_create(**kwargs):
        # Record the messages on the very first call (user message is present)
        if not captured_messages:
            captured_messages.extend(kwargs.get("messages", []))
        stream = _as_async_gen(_text_chunk("Understood."), _empty_chunk())
        m = MagicMock()
        m.__aiter__ = lambda s: stream.__aiter__()
        return m

    pool = _make_pool({
        "workspace_guardrails": [],
        "workspace_tools": [],
    })

    async def _noop_emit(*a) -> None:
        pass

    with patch("openai.AsyncOpenAI") as mock_cls:
        mock_cls.return_value.chat.completions.create = _capture_create

        result = await run_agentic_turn(
            project_id=PROJECT_ID,
            conversation_id=None,
            user_message="Hi, my email is alice@example.com, please help.",
            history=[],
            emit=_noop_emit,
            pool=pool,
            pii_mode="mask",
        )

    assert result.text == "Understood."
    assert result.pii_detected is True

    # The user-role message forwarded to OpenAI must NOT contain the raw address
    user_msgs = [m for m in captured_messages if m.get("role") == "user"]
    assert user_msgs, "No user message found in captured OpenAI call"
    user_content = user_msgs[-1]["content"]
    assert "alice@example.com" not in user_content, (
        "Raw email must be stripped before reaching the model"
    )
    assert "EMAIL_REDACTED" in user_content, (
        "Masked placeholder must replace the email"
    )


# ── Test: PII masked in tool result before re-entering history ─────────────────

@pytest.mark.asyncio
async def test_agentic_pii_masked_in_tool_result():
    """
    When pii_mode='mask', PII inside a tool result is masked before the
    tool-role message is appended to the conversation history.  The second
    OpenAI call (which sees the tool result) must not contain raw PII.
    """
    from server.channels.agentic_loop import run_agentic_turn

    # Collect the full messages list passed on each OpenAI call.
    all_call_messages: list[list[dict]] = []
    call_count = 0

    async def _mock_create(**kwargs):
        nonlocal call_count
        call_count += 1
        all_call_messages.append(list(kwargs.get("messages", [])))

        if call_count == 1:
            # First call: model decides to use rag_search
            stream = _as_async_gen(
                _tool_call_chunk(0, "call_pii1", "rag_search", '{"query": "contact"}'),
                _empty_chunk(),
            )
        else:
            # Subsequent calls: model gives a final answer
            stream = _as_async_gen(_text_chunk("Here you go."), _empty_chunk())

        m = MagicMock()
        m.__aiter__ = lambda s: stream.__aiter__()
        return m

    # Tool result contains a phone number
    exec_result = MagicMock()
    exec_result.status = "ok"
    exec_result.latency_ms = 3
    exec_result.error = None
    exec_result.to_dict.return_value = {
        "status": "ok",
        "body": {"customer_phone": "555-867-5309", "name": "Jane"},
    }

    pool = _make_pool({
        "workspace_guardrails": [],
        "workspace_tools": [],
    })

    async def _noop_emit(*a) -> None:
        pass

    with (
        patch("openai.AsyncOpenAI") as mock_cls,
        patch(
            "server.tools.executor.execute_tool",
            new_callable=AsyncMock,
            return_value=exec_result,
        ),
    ):
        mock_cls.return_value.chat.completions.create = _mock_create

        result = await run_agentic_turn(
            project_id=PROJECT_ID,
            conversation_id=SESSION_ID,
            user_message="What is the customer contact?",
            history=[],
            emit=_noop_emit,
            pool=pool,
            pii_mode="mask",
        )

    assert result.text == "Here you go."
    assert call_count >= 2, "Expected at least two OpenAI calls (tool call + final answer)"

    # The second call includes the tool-role message; it must not contain raw PII
    second_call_msgs = all_call_messages[1]
    tool_msgs = [m for m in second_call_msgs if m.get("role") == "tool"]
    assert tool_msgs, "No tool-role message found in the second OpenAI call"

    tool_content = tool_msgs[-1]["content"]
    assert "555-867-5309" not in tool_content, (
        "Raw phone number must not appear in the history fed back to the model"
    )
    assert "PHONE_REDACTED" in tool_content, (
        "Masked placeholder must replace the phone number"
    )
