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
from server.function_tools import execute_tool
from server.custom_tools import get_tools_for_project, execute_custom_action
from server.routes.widget_public import _build_system_prompt, _get_temperature, _trim_history_to_budget
from server.usage import get_rag_profile_for_project, max_tokens_for
from server.usage import check_query_limit, check_feature_access, increment_query_usage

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
    session_id: UUID | None = None   # B3: returned session for multi-turn chat
    confidence: float = Field(0.0, description="Cosine similarity of best matching chunk (0–1)")
    low_confidence: bool = Field(False, description="True when best match similarity is below 0.25")
    actions_taken: list[str] = Field(default_factory=list, description="Built-in tools invoked during this response")
    text_matched_sources: list[str] = Field(
        default_factory=list,
        description="Subset of sources that also matched via full-text search (hybrid mode only)",
    )


async def _retrieve_chunks_async(
    project_id: UUID,
    query_embedding: list[float],
    question: str,
    top_k: int,
) -> tuple[list[tuple[str, str]], float, set[str]]:
    """
    Retrieve top-K chunks by vector similarity, or hybrid search (vector + FTS via RRF).

    Returns:
        chunks    : list of (chunk_text, filename) in ranked order
        max_sim   : best cosine similarity across all vector candidates (0–1)
        fts_files : set of filenames whose chunks also appeared in full-text results
    """
    settings = get_settings()
    pool = await get_pool()
    query_vec = Vector(query_embedding)
    threshold = settings.rag_similarity_threshold
    use_hybrid = (getattr(settings, "rag_search_mode", "hybrid") or "hybrid").lower() == "hybrid"

    # ── Vector search ──────────────────────────────────────────────────────────
    async with pool.acquire() as conn:
        vec_rows = await conn.fetch(
            """SELECT c.text, d.filename, (1 - (c.embedding <=> $2::vector)) AS similarity
               FROM chunks c
               JOIN documents d ON d.id = c.document_id
               WHERE d.project_id = $1 AND c.embedding IS NOT NULL
               ORDER BY c.embedding <=> $2::vector LIMIT $3""",
            project_id, query_vec, top_k,
        )

    max_sim = float(max((r["similarity"] for r in vec_rows), default=0.0))

    if not use_hybrid:
        relevant = [r for r in vec_rows if r["similarity"] > threshold]
        to_use = relevant if relevant else list(vec_rows[:2])
        return [(r["text"], r["filename"] or "document") for r in to_use], max_sim, set()

    # ── Full-text search ───────────────────────────────────────────────────────
    fts_rows: list = []
    try:
        async with pool.acquire() as conn:
            fts_rows = await conn.fetch(
                """SELECT c.text, d.filename
                   FROM chunks c
                   JOIN documents d ON d.id = c.document_id
                   WHERE d.project_id = $2
                     AND c.tsv @@ plainto_tsquery('english', $1)
                   ORDER BY ts_rank(c.tsv, plainto_tsquery('english', $1)) DESC
                   LIMIT $3""",
                question, project_id, top_k,
            )
    except Exception:
        logger.debug("_retrieve_chunks_async: FTS unavailable, using vector-only")

    # No FTS results — fall back to vector-only with threshold logic
    if not fts_rows:
        relevant = [r for r in vec_rows if r["similarity"] > threshold]
        to_use = relevant if relevant else list(vec_rows[:2])
        return [(r["text"], r["filename"] or "document") for r in to_use], max_sim, set()

    # ── Reciprocal Rank Fusion ────────────────────────────────────────────────
    k = 60
    _MISSING = 100  # rank penalty for chunks appearing in only one result set
    vec_rank: dict[str, int] = {r["text"]: i + 1 for i, r in enumerate(vec_rows)}
    fts_rank: dict[str, int] = {r["text"]: i + 1 for i, r in enumerate(fts_rows)}
    fts_texts: set[str] = {r["text"] for r in fts_rows}

    # Collect all unique chunk texts → filename mapping
    all_texts: dict[str, str] = {}
    for r in vec_rows:
        all_texts[r["text"]] = r["filename"] or "document"
    for r in fts_rows:
        all_texts.setdefault(r["text"], r["filename"] or "document")

    vec_sim_map: dict[str, float] = {r["text"]: float(r["similarity"]) for r in vec_rows}

    scored = sorted(
        all_texts.keys(),
        key=lambda t: (
            1.0 / (k + vec_rank.get(t, _MISSING)) +
            1.0 / (k + fts_rank.get(t, _MISSING))
        ),
        reverse=True,
    )

    # Keep top_k candidates, then apply similarity threshold.
    # Chunks that appear only in FTS (no vector score) are kept unless they'd push all
    # vector-scored chunks below threshold — in which case fall back to top-2.
    candidates = scored[:top_k]
    filtered = [t for t in candidates if vec_sim_map.get(t, threshold + 0.01) > threshold]
    if not filtered:
        filtered = candidates[:2]

    fts_files: set[str] = {all_texts[t] for t in filtered if t in fts_texts}
    return [(t, all_texts[t]) for t in filtered], max_sim, fts_files


def _build_retrieval_query(question: str, history: list[dict]) -> str:
    """
    Combine the current question with the last 2 user turns from history to
    produce a richer embedding query.  Helps follow-up questions like "tell me
    more" or "what about the price?" retrieve the right chunks even when the
    current question alone is too vague.

    Only used for the retrieval step — never sent to the model as-is.
    Falls back to the bare question when no history is present.
    """
    recent_user = [m["content"] for m in history if m["role"] == "user"][-2:]
    if not recent_user:
        return question
    # Put older context first, current question last so the embedding is
    # anchored to what the user is asking *now*.
    return " ".join(recent_user + [question])


def _build_messages_with_history(
    context_text: str,
    question: str,
    system_prompt: str,
    history: list[dict],
) -> list[dict]:
    """
    Assemble the OpenAI messages list for a conversation-aware RAG query.

    Layout:
      1. system  — RAG instructions only (no injected context)
      2. history — prior user/assistant turns (plain text, no context noise)
      3. user    — retrieved context for *this* question + current question

    Keeping context out of the system message means the history turns stay
    clean (they don't carry stale context from previous retrievals), and the
    model always knows exactly which chunks were retrieved for the current ask.
    """
    if context_text:
        final_user = (
            f"--- Context from documents ---\n{context_text}\n--- End context ---\n\n"
            f"{question}"
        )
    else:
        final_user = question

    return [
        {"role": "system", "content": system_prompt},
        *history,
        {"role": "user", "content": final_user},
    ]


async def _call_gpt4o(messages: list[dict], model: str, max_tokens: int = 800, temperature: float = 0.3) -> str:
    """Call OpenAI Chat Completions async; return assistant message content."""
    settings = get_settings()
    if not settings.openai_api_key:
        return settings.rag_fallback_answer
    resp = await async_openai.chat.completions.create(
        model=model,
        messages=messages,
        max_tokens=max_tokens,
        temperature=temperature,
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
    # If the caller authenticated with a project-bound API key, that binding is
    # an upper bound on what the key can touch — refuse cross-project requests.
    if current_user.bound_project_id and req.project_id and req.project_id != current_user.bound_project_id:
        raise HTTPException(403, detail="API key is bound to a different project")
    if req.project_id:
        await _verify_project_ownership(pool, req.project_id, current_user.user_id)
        project_id = req.project_id
    elif current_user.bound_project_id:
        # API key scoped to a specific project — use it instead of the default
        await _verify_project_ownership(pool, current_user.bound_project_id, current_user.user_id)
        project_id = current_user.bound_project_id
    else:
        project_id = await _get_user_default_project(pool, current_user.user_id)
    request_id = getattr(request.state, "correlation_id", "") or ""
    logger.info("query start project_id=%s request_id=%s question_len=%s", project_id, request_id, len(req.question or ""))
    await check_query_limit(pool, current_user.user_id)
    try:
        result = await _query_impl(request, req, t0, request_id, project_id)
        await increment_query_usage(pool, current_user.user_id)
        return result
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

    # Tier-aware breadth: higher tiers retrieve more chunks and pack more context.
    rag_profile = await get_rag_profile_for_project(pool, project_id)
    top_k = rag_profile["top_k"]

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

    max_tokens = max_tokens_for(rag_profile, cfg.get("response_length", "medium"))
    system_prompt = _build_system_prompt(system_prompt, bot_name, cfg)
    temperature = _get_temperature(cfg)

    history_limit = getattr(settings, "rag_conversation_history_limit", 5) or 5
    session_id = req.session_id

    # 1. Load conversation history BEFORE retrieval so we can enrich the embedding query.
    #    History is only fetched when a session_id is present; single-shot queries skip this.
    history_messages: list[dict] = []
    if session_id:
        try:
            async with pool.acquire() as conn:
                hist = await conn.fetch(
                    "SELECT role, content FROM messages "
                    "WHERE session_id = $1 ORDER BY created_at DESC LIMIT $2",
                    session_id, history_limit,
                )
            for r in reversed(hist):
                history_messages.append({
                    "role": "user" if r["role"] == "user" else "assistant",
                    "content": r["content"],
                })
            history_messages = _trim_history_to_budget(history_messages)
        except Exception:
            logger.warning("Failed to load history session_id=%s", session_id)

    # Auto-create session when none was provided (single-shot → conversational upgrade)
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

    # 2. Embed the question.
    #    When history is present, enrich the embedding query with the last 2 user turns
    #    so follow-up questions ("tell me more", "what about the price?") retrieve
    #    the right chunks even when the current question is under-specified on its own.
    bare_question = req.question.strip()
    retrieval_query = _build_retrieval_query(bare_question, history_messages)

    _eq_key = embedding_key(retrieval_query)
    query_embedding = embedding_cache.get(_eq_key)
    if query_embedding is None:
        try:
            query_vectors = await get_embeddings_batch([retrieval_query])
            query_embedding = query_vectors[0] if query_vectors else None
            if query_embedding is not None:
                embedding_cache.set(_eq_key, query_embedding)
        except Exception as e:
            logger.exception("Query embedding failed project_id=%s request_id=%s: %s", project_id, request_id, e)
            raise HTTPException(503, detail="Embedding service unavailable. Check OPENAI_API_KEY and network.")

    if not query_embedding:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        await _log_query(pool, project_id, req.question, fallback, [], elapsed_ms, session_id, None)
        return QueryOut(answer=fallback, sources=[], session_id=session_id)

    # 3. Retrieve top-K chunks (hybrid or vector search; also returns max_similarity + FTS hits).
    #    Pass retrieval_query to FTS as well — history context improves exact-term matching
    #    for follow-up questions that reference entities named in prior turns.
    max_sim: float = 0.0
    fts_sources: set[str] = set()
    try:
        chunks, max_sim, fts_sources = await _retrieve_chunks_async(
            project_id, query_embedding, retrieval_query, top_k
        )
    except Exception as e:
        logger.exception("Retrieval failed project_id=%s request_id=%s: %s", project_id, request_id, e)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        await _log_query(pool, project_id, req.question, fallback, [], elapsed_ms, session_id, None)
        return QueryOut(answer=fallback, sources=[], session_id=session_id)

    # 4. Build context and sources list (unique filenames, order preserved)
    if not chunks:
        no_context_message = (
            "I couldn't find any relevant content in your knowledge base for this question. "
            "Try rephrasing, or make sure you've uploaded documents that cover this topic and that they've finished processing."
        )
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        await _log_query(pool, project_id, req.question, no_context_message, [], elapsed_ms, session_id, max_sim)
        return QueryOut(answer=no_context_message, sources=[], session_id=session_id)

    context_parts = [f"[From {fn}]\n{text}" for text, fn in chunks]
    context_text = "\n\n".join(context_parts)
    sources = list(dict.fromkeys(fn for _, fn in chunks))

    max_context_chars = rag_profile["max_context_chars"]
    if len(context_text) > max_context_chars:
        context_text = context_text[:max_context_chars] + "\n\n[Context truncated.]"

    # 5. Call GPT-4o (with optional function calling).
    #    Layout: system (RAG prompt only) → history turns → user (context + question).
    #    Context is placed in the final user turn — not the system message — so that
    #    each turn's history is clean and the model can see exactly which chunks were
    #    retrieved for the current question.
    all_messages = _build_messages_with_history(context_text, bare_question, system_prompt, history_messages)

    # Default OFF: most chatbots are pure Q&A. Loading the built-in tool catalog
    # (~340 tokens of schema) on every query is pure waste unless the operator
    # opted in via `enable_actions=true` in chatbot_config.
    enable_tools = bool(cfg.get("enable_actions", False))
    all_tools = await get_tools_for_project(pool, project_id) if enable_tools else []
    call_kwargs: dict = {
        "model": chat_model,
        "messages": all_messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if enable_tools and all_tools:
        call_kwargs["tools"] = all_tools
        call_kwargs["tool_choice"] = "auto"

    tools_used: list[str] = []
    answer = fallback
    try:
        first_resp = await async_openai.chat.completions.create(**call_kwargs)
        choice = first_resp.choices[0]

        if enable_tools and choice.finish_reason == "tool_calls" and choice.message.tool_calls:
            # Execute each tool and collect results
            tool_messages: list = [choice.message]
            for tc in choice.message.tool_calls:
                fn_args = json.loads(tc.function.arguments)
                try:
                    if tc.function.name.startswith("custom_"):
                        result = await execute_custom_action(pool, project_id, tc.function.name, fn_args)
                    else:
                        result = await execute_tool(tc.function.name, fn_args, project_id, session_id, pool)
                except Exception as te:
                    result = {"error": str(te)}
                tools_used.append(tc.function.name)
                tool_messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(result),
                })

            # Second call: let GPT produce the final user-facing answer
            final_resp = await async_openai.chat.completions.create(
                model=chat_model,
                messages=all_messages + tool_messages,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            answer = (final_resp.choices[0].message.content or "").strip() or fallback
        else:
            answer = (choice.message.content or "").strip() or fallback
    except Exception as e:
        logger.exception("GPT-4o call failed project_id=%s request_id=%s: %s", project_id, request_id, e)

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
        "query done project_id=%s request_id=%s elapsed_ms=%s sources_count=%s tools=%s",
        project_id, request_id, elapsed_ms, len(sources), tools_used,
    )
    confidence = round(float(max_sim or 0.0), 3)
    return QueryOut(
        answer=answer,
        sources=sources,
        session_id=session_id,
        confidence=confidence,
        low_confidence=confidence < 0.25,
        actions_taken=tools_used,
        text_matched_sources=sorted(fts_sources),
    )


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

    if current_user.bound_project_id and req.project_id and req.project_id != current_user.bound_project_id:
        raise HTTPException(403, detail="API key is bound to a different project")
    if req.project_id:
        await _verify_project_ownership(pool, req.project_id, current_user.user_id)
        project_id = req.project_id
    elif current_user.bound_project_id:
        await _verify_project_ownership(pool, current_user.bound_project_id, current_user.user_id)
        project_id = current_user.bound_project_id
    else:
        project_id = await _get_user_default_project(pool, current_user.user_id)

    settings = get_settings()
    if not settings.openai_api_key:
        raise HTTPException(503, detail="OpenAI API key not set.")

    await check_feature_access(pool, current_user.user_id, "streaming")
    await check_query_limit(pool, current_user.user_id)

    # Tier-aware breadth (top_k, context cap, output cap).
    rag_profile = await get_rag_profile_for_project(pool, project_id)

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

    max_tokens = max_tokens_for(rag_profile, cfg.get("response_length", "medium"))
    system_prompt = _build_system_prompt(settings.rag_system_prompt, bot_name, cfg)
    temperature = _get_temperature(cfg)

    history_limit = getattr(settings, "rag_conversation_history_limit", 5) or 5
    session_id = req.session_id

    # Load history BEFORE retrieval so the enriched query benefits from prior context
    history_messages: list[dict] = []
    if session_id:
        try:
            async with pool.acquire() as conn:
                hist = await conn.fetch(
                    "SELECT role, content FROM messages "
                    "WHERE session_id = $1 ORDER BY created_at DESC LIMIT $2",
                    session_id, history_limit,
                )
            for r in reversed(hist):
                history_messages.append({
                    "role": "user" if r["role"] == "user" else "assistant",
                    "content": r["content"],
                })
            history_messages = _trim_history_to_budget(history_messages)
        except Exception:
            logger.warning("query_stream: failed to load history session_id=%s", session_id)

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

    bare_question = req.question.strip()
    retrieval_query = _build_retrieval_query(bare_question, history_messages)

    _eq_key_s = embedding_key(retrieval_query)
    query_embedding = embedding_cache.get(_eq_key_s)
    if query_embedding is None:
        try:
            query_vectors = await get_embeddings_batch([retrieval_query])
            query_embedding = query_vectors[0] if query_vectors else None
            if query_embedding is not None:
                embedding_cache.set(_eq_key_s, query_embedding)
        except Exception:
            raise HTTPException(503, detail="Embedding service unavailable.")

    if not query_embedding:
        async def _empty():
            yield f"data: {json.dumps({'type': 'token', 'content': fallback})}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'session_id': str(session_id) if session_id else None})}\n\n"
        return StreamingResponse(_empty(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    chunks, max_sim, _ = await _retrieve_chunks_async(
        project_id, query_embedding, retrieval_query, rag_profile["top_k"]
    )

    if not chunks:
        no_ctx = ("I couldn't find any relevant content in your knowledge base for this question. "
                  "Try rephrasing, or upload documents that cover this topic.")
        async def _no_ctx():
            yield f"data: {json.dumps({'type': 'token', 'content': no_ctx})}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'session_id': str(session_id) if session_id else None})}\n\n"
        return StreamingResponse(_no_ctx(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    context_parts = [f"[From {fn}]\n{text}" for text, fn in chunks]
    context_text = "\n\n".join(context_parts)
    if len(context_text) > rag_profile["max_context_chars"]:
        context_text = context_text[:rag_profile["max_context_chars"]] + "\n\n[Context truncated.]"
    sources = list(dict.fromkeys(fn for _, fn in chunks))

    all_messages = _build_messages_with_history(context_text, bare_question, system_prompt, history_messages)

    enable_tools = bool(cfg.get("enable_actions", False))
    all_tools = await get_tools_for_project(pool, project_id) if enable_tools else []

    async def _gen():
        full_answer = ""
        src_json = json.dumps(sources)
        tools_used: list[str] = []

        try:
            # If tools are enabled, do a non-streaming pass first to detect tool calls
            messages_for_stream = all_messages
            if enable_tools and all_tools:
                probe = await async_openai.chat.completions.create(
                    model=settings.chat_model,
                    messages=all_messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    tools=all_tools,
                    tool_choice="auto",
                )
                probe_choice = probe.choices[0]
                if probe_choice.finish_reason == "tool_calls" and probe_choice.message.tool_calls:
                    tool_messages: list = [probe_choice.message]
                    for tc in probe_choice.message.tool_calls:
                        fn_args = json.loads(tc.function.arguments)
                        try:
                            if tc.function.name.startswith("custom_"):
                                result = await execute_custom_action(pool, project_id, tc.function.name, fn_args)
                            else:
                                result = await execute_tool(tc.function.name, fn_args, project_id, session_id, pool)
                        except Exception as te:
                            result = {"error": str(te)}
                        tools_used.append(tc.function.name)
                        tool_messages.append({
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": json.dumps(result),
                        })
                    messages_for_stream = all_messages + tool_messages
                else:
                    # No tool calls — reuse already-received content to avoid a second API round-trip
                    content = (probe_choice.message.content or "").strip() or fallback
                    full_answer = content
                    yield f"data: {json.dumps({'type': 'token', 'content': content})}\n\n"
                    # Skip the streaming call below
                    elapsed_ms = int((time.monotonic() - t0) * 1000)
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
                    yield f"data: {json.dumps({'type': 'done', 'session_id': str(session_id) if session_id else None, 'sources': sources, 'actions_taken': tools_used})}\n\n"
                    await increment_query_usage(pool, current_user.user_id)
                    await _log_query(pool, project_id, req.question, full_answer, sources, elapsed_ms, session_id, max_sim)
                    return

            # Stream the final answer (after tool execution or when tools disabled)
            stream_resp = await async_openai.chat.completions.create(
                model=settings.chat_model,
                messages=messages_for_stream,
                max_tokens=max_tokens,
                temperature=temperature,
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

        yield f"data: {json.dumps({'type': 'done', 'session_id': str(session_id) if session_id else None, 'sources': sources, 'actions_taken': tools_used})}\n\n"

        await increment_query_usage(pool, current_user.user_id)
        await _log_query(pool, project_id, req.question, full_answer, sources, elapsed_ms, session_id, max_sim)

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
