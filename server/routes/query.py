"""
Phase 4: RAG query engine — embed question, retrieve top-K chunks, generate answer via GPT-4o.
POST /api/query and POST /api/chat; returns { answer, sources }; logs to queries table.
"""
from __future__ import annotations

import json
import logging
import time
from uuid import UUID

from fastapi import APIRouter, Depends, Request, HTTPException
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from pgvector import Vector

from server.auth import TokenData, get_current_user
from server.cache import embedding_cache, embedding_key
from server.config import get_settings
from server.database import get_pool
from server.embedding import get_embeddings_batch
from server.routes.widget_public import _build_system_prompt, _LENGTH_TOKENS

async_openai = AsyncOpenAI()

logger = logging.getLogger(__name__)

router = APIRouter(tags=["query"])


async def _get_user_default_project(pool, user_id: UUID) -> UUID:
    """Return the user's first project. Raises 404 if the user has no projects."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id FROM projects WHERE user_id = $1 ORDER BY created_at ASC LIMIT 1",
            user_id,
        )
    if not row:
        raise HTTPException(404, detail="No project found. Please complete login to initialize your workspace.")
    return row["id"]


async def _verify_project_ownership(pool, project_id: UUID, user_id: UUID) -> None:
    """Raise 404 if project_id does not belong to user_id."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id FROM projects WHERE id = $1 AND user_id = $2",
            project_id, user_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")


class QueryIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=8000)
    project_id: UUID | None = None
    session_id: UUID | None = None  # B3: optional conversation session


class QueryOut(BaseModel):
    answer: str
    sources: list[str] = Field(default_factory=list)
    session_id: UUID | None = None  # B3: returned session for multi-turn chat


async def _retrieve_chunks_async(project_id: UUID, query_embedding: list[float], top_k: int) -> list[tuple[str, str]]:
    """Return list of (chunk_text, document_filename) for top-K chunks by cosine similarity."""
    pool = await get_pool()
    query_vec = Vector(query_embedding)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT c.text, d.filename, (1 - (c.embedding <=> $2::vector)) AS similarity
            FROM chunks c
            JOIN documents d ON d.id = c.document_id
            WHERE d.project_id = $1 AND c.embedding IS NOT NULL
            ORDER BY c.embedding <=> $2::vector
            LIMIT $3
            """,
            project_id,
            query_vec,
            top_k,
        )
    relevant = [r for r in rows if r["similarity"] > get_settings().rag_similarity_threshold]
    rows_to_use = relevant if relevant else list(rows[:2])
    max_sim = float(max((r["similarity"] for r in rows), default=0.0))
    return [(r["text"], r["filename"] or "document") for r in rows_to_use], max_sim


def _build_messages(context_text: str, question: str, system_prompt: str) -> list[dict]:
    """Build OpenAI chat messages: system with context, user with question."""
    return [
        {"role": "system", "content": f"{system_prompt}\n\n--- Context from documents ---\n{context_text}\n--- End context ---"},
        {"role": "user", "content": question},
    ]


async def _call_gpt4o(messages: list[dict], model: str, max_tokens: int = 800) -> str:
    """Call OpenAI Chat Completions async; return assistant message content."""
    settings = get_settings()
    if not settings.openai_api_key:
        return settings.rag_fallback_answer
    resp = await async_openai.chat.completions.create(
        model=model,
        messages=messages,
        max_tokens=max_tokens,
        temperature=0.3,
    )
    if not resp.choices:
        return settings.rag_fallback_answer
    return (resp.choices[0].message.content or "").strip() or settings.rag_fallback_answer


@router.post("/api/query", response_model=QueryOut)
@router.post("/api/chat", response_model=QueryOut)
async def query(
    request: Request,
    req: QueryIn,
    current_user: TokenData = Depends(get_current_user),
) -> QueryOut:
    """
    RAG query: embed question, retrieve top-K chunks, generate answer with GPT-4o.
    Returns { answer, sources }. Logs to queries table for analytics.
    """
    t0 = time.monotonic()
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    if req.project_id:
        await _verify_project_ownership(pool, req.project_id, current_user.user_id)
        project_id = req.project_id
    else:
        project_id = await _get_user_default_project(pool, current_user.user_id)
    request_id = getattr(request.state, "correlation_id", "") or ""
    logger.info("query start project_id=%s request_id=%s question_len=%s", project_id, request_id, len(req.question or ""))
    try:
        return await _query_impl(request, req, t0, request_id, project_id)
    except HTTPException:
        raise
    except Exception as e:
        import traceback as _tb
        from server.config import get_settings
        _trace = _tb.format_exc()
        logger.exception(
            "query unhandled error project_id=%s request_id=%s error=%s\nFULL TRACEBACK:\n%s",
            project_id,
            request_id,
            e,
            _trace,
        )
        detail = "Query service temporarily unavailable. Please try again. If this persists, contact support with request_id: " + (request_id or "none")
        if get_settings().environment == "development":
            detail += " [Dev: " + type(e).__name__ + ": " + str(e) + "] [Trace: " + _trace.replace("\n", " | ") + "]"
        raise HTTPException(status_code=503, detail=detail)


async def _query_impl(_request: Request, req: QueryIn, t0: float, request_id: str, project_id: UUID) -> QueryOut:
    settings = get_settings()
    top_k = getattr(settings, "rag_top_k", 5) or 5
    system_prompt = getattr(settings, "rag_system_prompt", "") or ""
    fallback = getattr(settings, "rag_fallback_answer", "") or ""
    chat_model = getattr(settings, "chat_model", "gpt-4o") or "gpt-4o"

    # Early check: OpenAI key required for embeddings and chat (avoid useless retrieval with zero vectors)
    if not (settings.openai_api_key or getattr(settings, "openai_api_key", "")):
        raise HTTPException(
            503,
            detail="OpenAI API key not set. Add OPENAI_API_KEY to .env in the project root for embeddings and chat, then restart the server.",
        )

    try:
        pool = await get_pool()
    except RuntimeError:
        _detail = (
            "Database is still connecting or connection failed. Wait a few seconds and try again, or check DATABASE_URL and network."
            if (settings.database_url or "").strip()
            else "Database not available. Add DATABASE_URL to .env (Neon or Postgres connection string) and restart the server."
        )
        raise HTTPException(503, detail=_detail)

    # Load project config: chatbot_config (behavior) + widget_config (bot name)
    cfg: dict = {}
    bot_name = "Assistant"
    proj_row = None
    try:
        async with pool.acquire() as conn:
            proj_row = await conn.fetchrow(
                "SELECT chatbot_config, widget_config FROM projects WHERE id = $1",
                project_id,
            )
    except Exception as e:
        logger.warning(
            "Project config fetch failed (using defaults) project_id=%s request_id=%s: %s",
            project_id,
            request_id,
            e,
            exc_info=True,
        )
    if proj_row is not None:
        raw_wc = proj_row.get("widget_config")
        wc = json.loads(raw_wc) if isinstance(raw_wc, str) else (raw_wc or {})
        bot_name = (wc.get("bot_name") or "Assistant").strip() or "Assistant"

        raw_cc = proj_row.get("chatbot_config")
        cfg = json.loads(raw_cc) if isinstance(raw_cc, str) else (raw_cc or {})
        if cfg.get("fallback_answer"):
            fallback = cfg["fallback_answer"]

    max_tokens = _LENGTH_TOKENS.get(cfg.get("response_length", "medium"), 800)
    system_prompt = _build_system_prompt(system_prompt, bot_name, cfg)

    # 1. Embed the question (cache hit avoids OpenAI call for repeated questions)
    _eq_key = embedding_key(req.question.strip())
    query_embedding = embedding_cache.get(_eq_key)
    if query_embedding is None:
        try:
            query_vectors = await get_embeddings_batch([req.question.strip()])
            query_embedding = query_vectors[0] if query_vectors else None
            if query_embedding is not None:
                embedding_cache.set(_eq_key, query_embedding)
        except Exception as e:
            logger.exception("Query embedding failed project_id=%s request_id=%s: %s", project_id, request_id, e)
            raise HTTPException(503, detail="Embedding service unavailable. Check OPENAI_API_KEY and network.")

    if not query_embedding:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        await _log_query(pool, project_id, req.question, fallback, [], elapsed_ms, None, None)
        return QueryOut(answer=fallback, sources=[])

    # 2. Retrieve top-K chunks (B3, E1: also returns max_similarity)
    max_sim: float = 0.0
    try:
        chunks, max_sim = await _retrieve_chunks_async(project_id, query_embedding, top_k)
    except Exception as e:
        logger.exception("Retrieval failed project_id=%s request_id=%s: %s", project_id, request_id, e)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        await _log_query(pool, project_id, req.question, fallback, [], elapsed_ms, None, None)
        return QueryOut(answer=fallback, sources=[])

    # 3. Build context and sources list (unique filenames)
    if not chunks:
        no_context_message = (
            "I couldn't find any relevant content in your knowledge base for this question. "
            "Try rephrasing, or make sure you've uploaded documents that cover this topic and that they've finished processing."
        )
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        await _log_query(pool, project_id, req.question, no_context_message, [], elapsed_ms, None, max_sim)
        return QueryOut(answer=no_context_message, sources=[])

    context_parts = [f"[From {fn}]\n{text}" for text, fn in chunks]
    context_text = "\n\n".join(context_parts)
    sources = list(dict.fromkeys(fn for _, fn in chunks))  # preserve order, unique

    # 4. Cap context size to avoid token overflow
    max_context_chars = getattr(settings, "rag_max_context_chars", 12000) or 12000
    if len(context_text) > max_context_chars:
        context_text = context_text[:max_context_chars] + "\n\n[Context truncated.]"

    # B3: Load last 10 messages from session as conversation history
    history_messages: list[dict] = []
    session_id = req.session_id
    if session_id:
        try:
            async with pool.acquire() as conn:
                hist = await conn.fetch(
                    "SELECT role, content FROM messages WHERE session_id = $1 ORDER BY created_at DESC LIMIT 10",
                    session_id,
                )
            for r in reversed(hist):
                history_messages.append({"role": r["role"] if r["role"] == "user" else "assistant", "content": r["content"]})
        except Exception:
            pass

    # B3: Auto-create session if none provided
    if not session_id:
        try:
            async with pool.acquire() as conn:
                s_row = await conn.fetchrow(
                    "INSERT INTO chat_sessions (project_id, source) VALUES ($1, 'dashboard') RETURNING id",
                    project_id,
                )
            session_id = s_row["id"]
        except Exception as e:
            logger.warning("Failed to create session: %s", e)

    # 5. Call GPT-4o
    base_messages = _build_messages(context_text, req.question, system_prompt)
    # System must be first; history in the middle; current user question last
    all_messages = [base_messages[0]] + history_messages + [base_messages[1]] if history_messages else base_messages
    try:
        answer = await _call_gpt4o(all_messages, chat_model, max_tokens)
    except Exception as e:
        logger.exception("GPT-4o call failed project_id=%s request_id=%s: %s", project_id, request_id, e)
        answer = fallback

    elapsed_ms = int((time.monotonic() - t0) * 1000)

    # B3: Store user + assistant messages
    if session_id:
        try:
            src_json = json.dumps(sources)
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO messages (session_id, role, content) VALUES ($1, 'user', $2)",
                    session_id, req.question,
                )
                await conn.execute(
                    "INSERT INTO messages (session_id, role, content, sources, response_time_ms) VALUES ($1, 'assistant', $2, $3::jsonb, $4)",
                    session_id, answer, src_json, elapsed_ms,
                )
                await conn.execute("UPDATE chat_sessions SET updated_at = now() WHERE id = $1", session_id)
        except Exception as e:
            logger.warning("Failed to store session messages: %s", e)

    await _log_query(pool, project_id, req.question, answer, sources, elapsed_ms, session_id, max_sim)
    logger.info(
        "query done project_id=%s request_id=%s elapsed_ms=%s sources_count=%s",
        project_id, request_id, elapsed_ms, len(sources),
    )
    return QueryOut(answer=answer, sources=sources, session_id=session_id)


async def _log_query(
    pool, project_id: UUID, question: str, answer: str, sources: list[str],
    response_time_ms: int, session_id, max_similarity: float | None
) -> None:
    """Insert into queries table for analytics."""
    try:
        sources_json = json.dumps(sources) if sources is not None else "[]"
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO queries (project_id, question, answer, sources, response_time_ms, session_id, max_similarity)
                   VALUES ($1, $2, $3, $4::jsonb, $5, $6, $7)""",
                project_id, question, answer, sources_json, response_time_ms, session_id, max_similarity,
            )
    except Exception as e:
        logger.warning("Failed to log query: %s", e)


# ── Streaming endpoints ────────────────────────────────────────────────────────

@router.post("/api/query/stream")
@router.post("/api/chat/stream")
async def query_stream(
    _request: Request,
    req: QueryIn,
    current_user: TokenData = Depends(get_current_user),
) -> StreamingResponse:
    """
    Streaming SSE version of /api/query.
    Emits token events then a done event; saves session + logs analytics at the end.
    """
    t0 = time.monotonic()
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    if req.project_id:
        await _verify_project_ownership(pool, req.project_id, current_user.user_id)
        project_id = req.project_id
    else:
        project_id = await _get_user_default_project(pool, current_user.user_id)

    settings = get_settings()
    if not settings.openai_api_key:
        raise HTTPException(503, detail="OpenAI API key not set.")

    # Load project config
    cfg: dict = {}
    bot_name = "Assistant"
    fallback = settings.rag_fallback_answer
    try:
        async with pool.acquire() as conn:
            proj_row = await conn.fetchrow(
                "SELECT chatbot_config, widget_config FROM projects WHERE id = $1", project_id
            )
        if proj_row:
            raw_wc = proj_row.get("widget_config")
            wc = json.loads(raw_wc) if isinstance(raw_wc, str) else (raw_wc or {})
            bot_name = (wc.get("bot_name") or "Assistant").strip() or "Assistant"
            raw_cc = proj_row.get("chatbot_config")
            cfg = json.loads(raw_cc) if isinstance(raw_cc, str) else (raw_cc or {})
            if cfg.get("fallback_answer"):
                fallback = cfg["fallback_answer"]
    except Exception:
        pass

    max_tokens = _LENGTH_TOKENS.get(cfg.get("response_length", "medium"), 800)
    system_prompt = _build_system_prompt(settings.rag_system_prompt, bot_name, cfg)

    # Embed + retrieve (with embedding cache)
    _eq_key_s = embedding_key(req.question.strip())
    query_embedding = embedding_cache.get(_eq_key_s)
    if query_embedding is None:
        try:
            query_vectors = await get_embeddings_batch([req.question.strip()])
            query_embedding = query_vectors[0] if query_vectors else None
            if query_embedding is not None:
                embedding_cache.set(_eq_key_s, query_embedding)
        except Exception:
            raise HTTPException(503, detail="Embedding service unavailable.")

    if not query_embedding:
        async def _empty():
            yield f"data: {json.dumps({'type': 'token', 'content': fallback})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
        return StreamingResponse(_empty(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    chunks, max_sim = await _retrieve_chunks_async(project_id, query_embedding, settings.rag_top_k)

    if not chunks:
        no_ctx = ("I couldn't find any relevant content in your knowledge base for this question. "
                  "Try rephrasing, or upload documents that cover this topic.")
        async def _no_ctx():
            yield f"data: {json.dumps({'type': 'token', 'content': no_ctx})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
        return StreamingResponse(_no_ctx(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    context_parts = [f"[From {fn}]\n{text}" for text, fn in chunks]
    context_text = "\n\n".join(context_parts)
    if len(context_text) > settings.rag_max_context_chars:
        context_text = context_text[:settings.rag_max_context_chars] + "\n\n[Context truncated.]"
    sources = list(dict.fromkeys(fn for _, fn in chunks))

    # Session + history
    session_id = req.session_id
    history_messages: list[dict] = []
    if session_id:
        try:
            async with pool.acquire() as conn:
                hist = await conn.fetch(
                    "SELECT role, content FROM messages WHERE session_id = $1 ORDER BY created_at DESC LIMIT 10",
                    session_id,
                )
            for r in reversed(hist):
                history_messages.append({"role": r["role"] if r["role"] == "user" else "assistant", "content": r["content"]})
        except Exception:
            pass

    if not session_id:
        try:
            async with pool.acquire() as conn:
                s_row = await conn.fetchrow(
                    "INSERT INTO chat_sessions (project_id, source) VALUES ($1, 'dashboard') RETURNING id",
                    project_id,
                )
            session_id = s_row["id"]
        except Exception:
            pass

    base_msgs = _build_messages(context_text, req.question, system_prompt)
    all_messages = [base_msgs[0]] + history_messages + [base_msgs[1]] if history_messages else base_msgs

    async def _gen():
        full_answer = ""
        src_json = json.dumps(sources)

        try:
            stream_resp = await async_openai.chat.completions.create(
                model=settings.chat_model,
                messages=all_messages,
                max_tokens=max_tokens,
                temperature=0.3,
                stream=True,
            )
            async for chunk in stream_resp:
                if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                    token = chunk.choices[0].delta.content
                    full_answer += token
                    yield f"data: {json.dumps({'type': 'token', 'content': token})}\n\n"
        except Exception:
            logger.exception("query_stream: GPT error project_id=%s", project_id)
            yield f"data: {json.dumps({'type': 'error', 'content': 'Something went wrong.'})}\n\n"
            return

        if not full_answer:
            full_answer = fallback
            yield f"data: {json.dumps({'type': 'token', 'content': fallback})}\n\n"

        elapsed_ms = int((time.monotonic() - t0) * 1000)

        # Store session messages
        if session_id:
            try:
                async with pool.acquire() as conn:
                    await conn.execute(
                        "INSERT INTO messages (session_id, role, content) VALUES ($1, 'user', $2)",
                        session_id, req.question,
                    )
                    await conn.execute(
                        "INSERT INTO messages (session_id, role, content, sources, response_time_ms)"
                        " VALUES ($1, 'assistant', $2, $3::jsonb, $4)",
                        session_id, full_answer, src_json, elapsed_ms,
                    )
                    await conn.execute(
                        "UPDATE chat_sessions SET updated_at = now() WHERE id = $1", session_id
                    )
            except Exception as e:
                logger.warning("query_stream: failed to store messages: %s", e)

        yield f"data: {json.dumps({'type': 'done', 'session_id': str(session_id) if session_id else None, 'sources': sources})}\n\n"

        await _log_query(pool, project_id, req.question, full_answer, sources, elapsed_ms, session_id, max_sim)

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
