"""
Phase 4: RAG query engine — embed question, retrieve top-K chunks, generate answer via GPT-4o.
POST /api/query and POST /api/chat; returns { answer, sources }; logs to queries table.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from uuid import UUID

from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel, Field

from pgvector import Vector

from server.config import get_settings
from server.database import get_pool
from server.embedding import get_embeddings_batch

logger = logging.getLogger(__name__)

router = APIRouter(tags=["query"])

# Default project (same as schema seed)
DEFAULT_PROJECT_ID = UUID("00000000-0000-0000-0000-000000000001")


class QueryIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=8000)
    project_id: UUID | None = None


class QueryOut(BaseModel):
    answer: str
    sources: list[str] = Field(default_factory=list)


async def _retrieve_chunks_async(project_id: UUID, query_embedding: list[float], top_k: int) -> list[tuple[str, str]]:
    """Return list of (chunk_text, document_filename) for top-K chunks by vector similarity."""
    pool = await get_pool()
    # pgvector: pass Vector so asyncpg encodes correctly for ORDER BY embedding <-> $2
    query_vec = Vector(query_embedding)
    async with (await pool.acquire()) as conn:
        rows = await conn.fetch(
            """
            SELECT c.text, d.filename
            FROM chunks c
            JOIN documents d ON d.id = c.document_id
            WHERE d.project_id = $1 AND c.embedding IS NOT NULL
            ORDER BY c.embedding <-> $2
            LIMIT $3
            """,
            project_id,
            query_vec,
            top_k,
        )
    return [(r["text"], r["filename"] or "document") for r in rows]


def _build_messages(context_text: str, question: str, system_prompt: str) -> list[dict]:
    """Build OpenAI chat messages: system with context, user with question."""
    return [
        {"role": "system", "content": f"{system_prompt}\n\n--- Context from documents ---\n{context_text}\n--- End context ---"},
        {"role": "user", "content": question},
    ]


def _call_gpt4o(messages: list[dict], model: str) -> str:
    """Call OpenAI Chat Completions (GPT-4o); return assistant message content."""
    from openai import OpenAI

    settings = get_settings()
    api_key = settings.openai_api_key or getattr(settings, "openai_api_key", "")
    if not api_key:
        return get_settings().rag_fallback_answer
    client = OpenAI(api_key=api_key)
    resp = client.chat.completions.create(
        model=model,
        messages=messages,
        max_tokens=2048,
        temperature=0.3,
    )
    if not resp.choices:
        return get_settings().rag_fallback_answer
    return (resp.choices[0].message.content or "").strip() or get_settings().rag_fallback_answer


@router.post("/api/query", response_model=QueryOut)
@router.post("/api/chat", response_model=QueryOut)
async def query(request: Request, req: QueryIn) -> QueryOut:
    """
    RAG query: embed question, retrieve top-K chunks, generate answer with GPT-4o.
    Returns { answer, sources }. Logs to queries table for analytics.
    """
    t0 = time.monotonic()
    project_id = req.project_id or DEFAULT_PROJECT_ID
    request_id = getattr(request.state, "correlation_id", "") or ""
    logger.info("query start project_id=%s request_id=%s question_len=%s", project_id, request_id, len(req.question or ""))
    try:
        return await _query_impl(request, req, t0, request_id, project_id)
    except HTTPException:
        raise
    except Exception as e:
        from server.config import get_settings
        logger.exception(
            "query unhandled error project_id=%s request_id=%s error=%s",
            project_id,
            request_id,
            e,
        )
        detail = "Query service temporarily unavailable. Please try again. If this persists, contact support with request_id: " + (request_id or "none")
        if get_settings().environment == "development":
            detail += " [Dev: " + type(e).__name__ + ": " + str(e) + "]"
        raise HTTPException(status_code=503, detail=detail)


async def _query_impl(request: Request, req: QueryIn, t0: float, request_id: str, project_id: UUID) -> QueryOut:
    settings = get_settings()
    top_k = getattr(settings, "rag_top_k", 5) or 5
    system_prompt = getattr(settings, "rag_system_prompt", "") or ""
    fallback = getattr(settings, "rag_fallback_answer", "") or ""
    chat_model = getattr(settings, "chat_model", "gpt-4o") or "gpt-4o"

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    # Phase 6: override from project chatbot_config if present (proj_row can be None if project missing)
    proj_row = None
    try:
        async with (await pool.acquire()) as conn:
            proj_row = await conn.fetchrow(
                "SELECT chatbot_config FROM projects WHERE id = $1",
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
    if proj_row is not None and proj_row.get("chatbot_config"):
        cfg = proj_row["chatbot_config"] or {}
        if cfg.get("fallback_answer"):
            fallback = cfg["fallback_answer"]
        if cfg.get("personality") or cfg.get("language"):
            extra = []
            if cfg.get("personality"):
                extra.append(f"Tone: {cfg['personality']}.")
            if cfg.get("language"):
                extra.append(f"Respond in language code: {cfg['language']}.")
            if extra:
                system_prompt = (system_prompt or "").rstrip() + "\n\n" + " ".join(extra)

    # 1. Embed the question (same model as chunks)
    try:
        query_vectors = get_embeddings_batch([req.question.strip()])
        query_embedding = query_vectors[0] if query_vectors else None
    except Exception as e:
        logger.exception("Query embedding failed project_id=%s request_id=%s: %s", project_id, request_id, e)
        raise HTTPException(503, detail="Embedding service unavailable")

    if not query_embedding:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        await _log_query(pool, project_id, req.question, fallback, [], elapsed_ms)
        return QueryOut(answer=fallback, sources=[])

    # 2. Retrieve top-K chunks
    try:
        chunks = await _retrieve_chunks_async(project_id, query_embedding, top_k)
    except Exception as e:
        logger.exception("Retrieval failed project_id=%s request_id=%s: %s", project_id, request_id, e)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        await _log_query(pool, project_id, req.question, fallback, [], elapsed_ms)
        return QueryOut(answer=fallback, sources=[])

    # 3. Build context and sources list (unique filenames)
    if not chunks:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        await _log_query(pool, project_id, req.question, fallback, [], elapsed_ms)
        return QueryOut(answer=fallback, sources=[])

    context_parts = [f"[From {fn}]\n{text}" for text, fn in chunks]
    context_text = "\n\n".join(context_parts)
    sources = list(dict.fromkeys(fn for _, fn in chunks))  # preserve order, unique

    # 4. Phase 7: Cap context size to avoid token overflow (GPT-4o 128k window; ~4 chars/token)
    max_context_chars = getattr(settings, "rag_max_context_chars", 12000) or 12000
    if len(context_text) > max_context_chars:
        context_text = context_text[:max_context_chars] + "\n\n[Context truncated.]"

    # 5. Call GPT-4o (run sync client in thread to avoid blocking)
    messages = _build_messages(context_text, req.question, system_prompt)
    try:
        answer = await asyncio.to_thread(_call_gpt4o, messages, chat_model)
    except Exception as e:
        logger.exception("GPT-4o call failed project_id=%s request_id=%s: %s", project_id, request_id, e)
        answer = fallback

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    await _log_query(pool, project_id, req.question, answer, sources, elapsed_ms)
    logger.info(
        "query done project_id=%s request_id=%s elapsed_ms=%s sources_count=%s",
        project_id,
        request_id,
        elapsed_ms,
        len(sources),
    )
    return QueryOut(answer=answer, sources=sources)


async def _log_query(pool, project_id: UUID, question: str, answer: str, sources: list[str], response_time_ms: int) -> None:
    """Insert into queries table for analytics. sources stored as JSONB (pass JSON string for asyncpg)."""
    try:
        sources_json = json.dumps(sources) if sources is not None else "[]"
        async with (await pool.acquire()) as conn:
            await conn.execute(
                """
                INSERT INTO queries (project_id, question, answer, sources, response_time_ms)
                VALUES ($1, $2, $3, $4::jsonb, $5)
                """,
                project_id,
                question,
                answer,
                sources_json,
                response_time_ms,
            )
    except Exception as e:
        logger.warning("Failed to log query: %s", e)
