"""
SSE streaming utilities.

/api/query/stream        — handled by query.py (includes function calling)
/api/widget/query/stream — handled by widget_public.py (includes function calling + PII/moderation)

_build_sse_response is kept as a shared utility.
"""
from __future__ import annotations

import json
import logging
import time
from typing import AsyncGenerator
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field

from server.config import get_settings
from server.database import get_pool
from server.embedding import get_embeddings_batch
from server.routes.widget_public import _build_system_prompt, _is_conversational, _trim_history_to_budget
from server.usage import get_rag_profile_for_project, max_tokens_for

logger = logging.getLogger(__name__)

router = APIRouter(tags=["stream"])


class StreamQueryIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=8000)
    project_id: UUID | None = None
    session_id: UUID | None = None


class WidgetStreamQueryIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=8000)
    project_id: UUID
    session_id: UUID | None = None


async def _retrieve_chunks(project_id: UUID, query_embedding: list[float], top_k: int) -> tuple[list[str], list[str], float]:
    """Return (chunk_texts, sources, max_similarity)."""
    from pgvector import Vector
    pool = await get_pool()
    query_vec = Vector(query_embedding)
    settings = get_settings()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT c.text, d.filename, (1 - (c.embedding <=> $2::vector)) AS similarity
               FROM chunks c
               JOIN documents d ON d.id = c.document_id
               WHERE d.project_id = $1 AND c.embedding IS NOT NULL
               ORDER BY c.embedding <=> $2::vector LIMIT $3""",
            project_id, query_vec, top_k,
        )
    if not rows:
        return [], [], 0.0
    max_sim = float(max(r["similarity"] for r in rows))
    relevant = [r for r in rows if r["similarity"] > settings.rag_similarity_threshold]
    to_use = relevant if relevant else list(rows[:2])
    texts = [r["text"] for r in to_use]
    sources = list(dict.fromkeys(r["filename"] or "document" for r in to_use))
    return texts, sources, max_sim


async def _store_messages(pool, session_id: UUID, question: str, answer: str, sources: list[str], elapsed_ms: int) -> "UUID | None":
    """Store user + assistant messages. Returns the assistant message id (for feedback buttons)."""
    try:
        src_json = json.dumps(sources)
        async with pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO messages (session_id, role, content) VALUES ($1, 'user', $2)",
                session_id, question,
            )
            row = await conn.fetchrow(
                "INSERT INTO messages (session_id, role, content, sources, response_time_ms) VALUES ($1, 'assistant', $2, $3::jsonb, $4) RETURNING id",
                session_id, answer, src_json, elapsed_ms,
            )
            await conn.execute(
                "UPDATE chat_sessions SET updated_at = now() WHERE id = $1", session_id
            )
        return row["id"] if row else None
    except Exception as e:
        logger.warning("Failed to store messages session_id=%s: %s", session_id, e)
        return None


async def _ensure_session(pool, project_id: UUID, session_id: UUID | None, source: str = "widget") -> UUID:
    """Return existing session_id or create a new one."""
    if session_id:
        async with pool.acquire() as conn:
            row = await conn.fetchrow("SELECT id FROM chat_sessions WHERE id = $1 AND project_id = $2", session_id, project_id)
        if row:
            return session_id
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO chat_sessions (project_id, source) VALUES ($1, $2) RETURNING id",
            project_id, source,
        )
    return row["id"]


async def _stream_openai(
    messages: list[dict],
    model: str,
    max_tokens: int,
    timeout: int,
    request=None,
) -> AsyncGenerator[str, None]:
    """
    Stream OpenAI chat completions, yielding SSE lines.

    If ``request`` is provided, every 8 chunks we poll
    ``request.is_disconnected()`` and abort the upstream stream when the
    client has disconnected — saves OpenAI tokens and DB pool slots when
    users close the tab.
    """
    from openai import AsyncOpenAI
    settings = get_settings()
    client = AsyncOpenAI(api_key=settings.openai_api_key, timeout=timeout)
    stream = None
    try:
        stream = await client.chat.completions.create(
            model=model,
            messages=messages,
            max_tokens=max_tokens,
            temperature=0.3,
            stream=True,
        )
        i = 0
        async for chunk in stream:
            i += 1
            if request is not None and (i & 7) == 0:
                try:
                    if await request.is_disconnected():
                        logger.info("stream: client disconnected; aborting OpenAI stream")
                        break
                except Exception:
                    pass
            if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                yield f"data: {json.dumps({'type': 'token', 'content': chunk.choices[0].delta.content})}\n\n"
    except Exception as e:
        logger.exception("SSE stream error: %s", e)
        yield f"data: {json.dumps({'type': 'error', 'content': 'Stream error. Please try again.'})}\n\n"
    finally:
        # Best-effort cleanup of the underlying httpx stream.
        try:
            if stream is not None and hasattr(stream, "aclose"):
                await stream.aclose()
        except Exception:
            logger.debug("stream: aclose failed", exc_info=True)


async def _build_sse_response(
    project_id: UUID,
    question: str,
    session_id: UUID | None,
    pool,
    source: str = "widget",
    request=None,
) -> AsyncGenerator[str, None]:
    """Core SSE generator shared by authenticated and widget endpoints."""
    settings = get_settings()
    t0 = time.monotonic()

    # Tier-aware breadth (top_k, context cap, output cap).
    rag_profile = await get_rag_profile_for_project(pool, project_id)

    # Load project config
    cfg: dict = {}
    bot_name = "Assistant"
    fallback = settings.rag_fallback_answer
    try:
        async with pool.acquire() as conn:
            proj = await conn.fetchrow(
                "SELECT widget_config, chatbot_config FROM projects WHERE id = $1", project_id
            )
        if proj:
            wc = proj["widget_config"]
            if isinstance(wc, str):
                wc = json.loads(wc)
            bot_name = ((wc or {}).get("bot_name") or "Assistant").strip()
            cc = proj["chatbot_config"]
            if isinstance(cc, str):
                cc = json.loads(cc)
            cfg = cc or {}
            if cfg.get("fallback_answer"):
                fallback = cfg["fallback_answer"]
    except Exception:
        logger.exception("stream: failed to load project config %s", project_id)

    # Small-talk gets a minimal system prompt (saves ~1K tokens/turn). The
    # full identity/tone/length/restricted-topics block is overkill for "hi".
    _is_smalltalk = _is_conversational(question)
    if _is_smalltalk:
        system_prompt = (
            f"You are {bot_name or 'Assistant'}. Reply briefly and warmly."
        )
    else:
        system_prompt = _build_system_prompt(settings.rag_system_prompt, bot_name, cfg)
    max_tokens = max_tokens_for(rag_profile, cfg.get("response_length", "medium"))

    # Ensure session
    sid = await _ensure_session(pool, project_id, session_id, source)
    yield f"data: {json.dumps({'type': 'session_id', 'content': str(sid)})}\n\n"

    # Load conversation history (last 6 messages = 3 turns)
    history_messages: list[dict] = []
    try:
        async with pool.acquire() as conn:
            hist = await conn.fetch(
                "SELECT role, content FROM messages WHERE session_id = $1 ORDER BY created_at DESC LIMIT 6",
                sid,
            )
        for r in reversed(hist):
            history_messages.append({"role": r["role"] if r["role"] == "user" else "assistant", "content": r["content"]})
        history_messages = _trim_history_to_budget(history_messages)
    except Exception:
        pass

    # Embed question unless conversational (reuse the classification above)
    chunks: list[str] = []
    sources: list[str] = []
    max_sim = 0.0
    skip_retrieval = _is_smalltalk
    if not skip_retrieval:
        try:
            vecs = await get_embeddings_batch([question.strip()])
            if vecs:
                chunks, sources, max_sim = await _retrieve_chunks(project_id, vecs[0], rag_profile["top_k"])
        except Exception as e:
            logger.exception("stream: embedding/retrieval failed: %s", e)

    # Cache-friendly layout: chunks in user message, not system prompt.
    if chunks:
        context_text = "\n\n".join(chunks)
        max_chars = rag_profile["max_context_chars"]
        if len(context_text) > max_chars:
            context_text = context_text[:max_chars]
        user_content = (
            "RELEVANT INFORMATION:\n"
            f"{context_text}\n\n"
            f"QUESTION: {question}"
        )
    else:
        user_content = question

    # Strict mode + no context → fallback immediately
    if cfg.get("strict_mode") and not chunks and not skip_retrieval:
        yield f"data: {json.dumps({'type': 'token', 'content': fallback})}\n\n"
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        await _store_messages(pool, sid, question, fallback, [], elapsed_ms)
        yield f"data: {json.dumps({'type': 'done', 'session_id': str(sid)})}\n\n"
        return

    messages_payload = [
        {"role": "system", "content": system_prompt},
        *history_messages,
        {"role": "user", "content": user_content},
    ]

    # Stream tokens
    full_answer = ""
    async for chunk in _stream_openai(messages_payload, settings.chat_model, max_tokens, settings.openai_timeout, request=request):
        yield chunk
        # Accumulate answer from token events
        try:
            data = json.loads(chunk.removeprefix("data: ").strip())
            if data.get("type") == "token":
                full_answer += data.get("content", "")
        except Exception:
            pass

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    if not full_answer:
        full_answer = fallback

    # Store messages + emit message_id for widget feedback buttons
    msg_id = await _store_messages(pool, sid, question, full_answer, sources, elapsed_ms)
    if msg_id:
        yield f"data: {json.dumps({'type': 'message_id', 'content': str(msg_id)})}\n\n"
    try:
        src_json = json.dumps(sources)
        async with pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO queries (project_id, question, answer, sources, response_time_ms, session_id, max_similarity) VALUES ($1,$2,$3,$4::jsonb,$5,$6,$7)",
                project_id, question, full_answer, src_json, elapsed_ms, sid, max_sim or None,
            )
    except Exception as e:
        logger.warning("stream: failed to log query: %s", e)

    yield f"data: {json.dumps({'type': 'done', 'session_id': str(sid)})}\n\n"


# NOTE: /api/query/stream is handled by query.py (registered first; includes function calling).
# NOTE: /api/widget/query/stream is handled by widget_public.py (registered first; includes function calling + PII/moderation).
# _build_sse_response above is kept as a utility for potential future use.
