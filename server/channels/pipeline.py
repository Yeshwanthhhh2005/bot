"""
Unified RAG query pipeline that all channels route through.
Extracts the core query logic from widget_public.py so it can be reused
by any channel (widget, Slack, WhatsApp, Discord, etc.).

CIRCULAR IMPORT NOTE: this module and widget_public.py import each other.
Both cross-imports are deferred inside function bodies so there is no
circular import at module load time.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Optional
from uuid import UUID

logger = logging.getLogger(__name__)


def _is_conversational(question: str) -> bool:
    """True only when the entire message is a greeting/small-talk requiring no RAG."""
    q = "".join(c for c in question.lower().strip() if c.isalnum() or c == " ").strip()
    exact = {
        "hi", "hello", "hey", "howdy", "hola", "yo", "whats up", "what is up",
        "hi there", "hello there", "hey there",
        "how are you", "how r you", "how ru", "how ya doing", "how you doing",
        "who are you", "what are you", "whats your name", "what is your name",
        "who am i talking to", "tell me about yourself",
        "thanks", "thank you", "thx", "ty", "tq", "tyvm", "thanks so much",
        "thank you so much", "many thanks",
        "goodbye", "bye", "bye bye", "see you", "see ya", "take care", "cya", "later",
        "okay", "ok", "sure", "yeah", "yup", "nope", "got it",
    }
    if q in exact:
        return True
    if len(q) == 0 or (len(q) <= 1 and q.isalpha()):
        return True
    return False


async def get_or_create_channel_session(
    pool,
    project_id: UUID,
    channel: str,
    channel_conversation_id: str,
    channel_user_id: str,
) -> UUID:
    """Map a channel conversation to a BotGPT session, creating one if needed."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT session_id FROM channel_session_map
               WHERE project_id = $1 AND channel = $2 AND channel_conversation_id = $3""",
            project_id, channel, channel_conversation_id,
        )
        if row:
            return row["session_id"]

        session_row = await conn.fetchrow(
            """INSERT INTO chat_sessions (project_id, source, metadata)
               VALUES ($1, $2, $3::jsonb)
               RETURNING id""",
            project_id, channel,
            json.dumps({
                "channel_user_id": channel_user_id,
                "channel_conversation_id": channel_conversation_id,
            }),
        )
        session_id = session_row["id"]

        await conn.execute(
            """INSERT INTO channel_session_map
               (project_id, channel, channel_conversation_id, session_id, channel_user_id)
               VALUES ($1, $2, $3, $4, $5)
               ON CONFLICT (project_id, channel, channel_conversation_id) DO NOTHING""",
            project_id, channel, channel_conversation_id, session_id, channel_user_id,
        )
        return session_id


async def process_query(
    pool,
    project_id: UUID,
    question: str,
    session_id: Optional[UUID] = None,
    channel: str = "widget",
    channel_user_id: Optional[str] = None,
    user_name: Optional[str] = None,
    user_email: Optional[str] = None,
    background_tasks=None,
) -> dict:
    """
    Core RAG pipeline shared by all channels.

    Steps:
      1. Look up project + chatbot config
      2. Check plan query limit
      3. Get or create session
      4. Load conversation history (last 6 messages)
      5. Decide if retrieval is needed (skip for pure small-talk)
      6. Embed the question
      7. Hybrid search (vector + FTS with RRF)
      8. Build system prompt with context
      9. Call GPT with optional function-calling tools
     10. Handle tool calls if any
     11. Save user + assistant messages to the session
     12. Log to queries table (fire-and-forget)
     13. Increment usage
     14. Fire webhooks (background)

    Returns:
        {
            "answer": str,
            "sources": list[str],
            "confidence": float,
            "low_confidence": bool,
            "session_id": UUID | None,
            "message_id": UUID | None,
            "suggested_topics": list[str],
            "action_taken": str | None,
        }
    """
    # Deferred imports to avoid circular dependencies at module load time
    from openai import AsyncOpenAI
    from server.config import get_settings
    from server.embedding import get_embeddings_batch
    from server.function_tools import execute_tool
    from server.custom_tools import get_tools_for_project, execute_custom_action
    from server.usage import (
        check_query_limit,
        get_plan_for_user,
        get_rag_profile,
        increment_query_usage,
        max_tokens_for,
    )
    from server.webhooks import fire_webhooks_for_trigger
    from server.cache import embedding_cache, embedding_key
    from server.routes.widget_public import (
        _build_system_prompt,
        _get_temperature,
        _retrieve_chunks_hybrid,
        _trim_history_to_budget,
    )

    settings = get_settings()
    t0 = time.monotonic()

    # ── Resolve project owner ────────────────────────────────────────────────
    async with pool.acquire() as conn:
        owner_row = await conn.fetchrow(
            "SELECT user_id FROM projects WHERE id = $1", project_id
        )
    if not owner_row or not owner_row["user_id"]:
        raise ValueError(f"Project {project_id} not found")
    owner_id = owner_row["user_id"]

    # ── Plan enforcement ──────────────────────────────────────────────────────
    await check_query_limit(pool, owner_id)

    # ── Tier-aware RAG breadth ────────────────────────────────────────────────
    # Higher tiers get top_k=50 + 100K context for comprehensive answers; lower
    # tiers fall back to conservative top_k=10 + 15K context to control cost.
    _plan = await get_plan_for_user(pool, owner_id)
    rag_profile = get_rag_profile(_plan.get("id"))

    # ── Load project config ──────────────────────────────────────────────────
    fallback = settings.rag_fallback_answer
    max_tokens = 800
    bot_name = "Assistant"
    cfg: dict = {}
    bot_type = "rag_faq"
    agentic_model = "gpt-4o"

    try:
        async with pool.acquire() as conn:
            proj = await conn.fetchrow(
                "SELECT widget_config, chatbot_config, bot_type, agentic_model FROM projects WHERE id = $1",
                project_id,
            )
        if proj:
            raw_wc = proj.get("widget_config")
            wc = json.loads(raw_wc) if isinstance(raw_wc, str) else (raw_wc or {})
            bot_name = (wc.get("bot_name") or "Assistant").strip() or "Assistant"

            raw_cc = proj.get("chatbot_config")
            cfg = json.loads(raw_cc) if isinstance(raw_cc, str) else (raw_cc or {})

            if cfg.get("fallback_answer"):
                fallback = cfg["fallback_answer"]

            max_tokens = max_tokens_for(rag_profile, cfg.get("response_length", "medium"))
            bot_type = (proj.get("bot_type") or "rag_faq")
            agentic_model = (proj.get("agentic_model") or "gpt-4o")
    except Exception:
        logger.exception("process_query: failed to load project config for %s", project_id)

    # ── Build system prompt ──────────────────────────────────────────────────
    system_prompt = _build_system_prompt(settings.rag_system_prompt, bot_name, cfg)

    # ── Session management ───────────────────────────────────────────────────
    if session_id:
        try:
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT id FROM chat_sessions WHERE id = $1 AND project_id = $2",
                    session_id, project_id,
                )
            if not row:
                session_id = None
        except Exception:
            logger.exception("process_query: failed to validate session_id %s", session_id)
            session_id = None

    if not session_id:
        try:
            meta: dict = {}
            if channel_user_id:
                meta["channel_user_id"] = channel_user_id
            if user_name:
                meta["user_name"] = user_name
            if user_email:
                meta["user_email"] = user_email
            async with pool.acquire() as conn:
                s_row = await conn.fetchrow(
                    "INSERT INTO chat_sessions (project_id, source, metadata)"
                    " VALUES ($1, $2, $3::jsonb) RETURNING id",
                    project_id, channel, json.dumps(meta),
                )
            session_id = s_row["id"]
            # Fire on_new_conversation webhook (best-effort)
            try:
                await fire_webhooks_for_trigger(
                    pool, project_id, "on_new_conversation",
                    {"session_id": str(session_id), "channel": channel,
                     "user_email": user_email, "user_name": user_name},
                )
            except Exception:
                logger.exception("process_query: on_new_conversation fire failed")
        except Exception:
            logger.exception("process_query: failed to create session for project %s", project_id)

    # ── Contact resolution (fire-and-forget) ─────────────────────────────────
    if session_id and (user_email or channel_user_id):
        from server.contacts import resolve_contact
        asyncio.create_task(resolve_contact(
            pool,
            project_id,
            email=user_email,
            name=user_name,
            channel=channel,
            channel_user_id=channel_user_id,
            session_id=session_id,
        ))

    # ── Load conversation history (last 6 messages = 3 turns) ───────────────
    history_messages: list[dict] = []
    if session_id:
        try:
            async with pool.acquire() as conn:
                hist = await conn.fetch(
                    "SELECT role, content FROM messages WHERE session_id = $1 "
                    "ORDER BY created_at DESC LIMIT 6",
                    session_id,
                )
            for r in reversed(hist):
                history_messages.append({
                    "role": "user" if r["role"] == "user" else "assistant",
                    "content": r["content"],
                })
            history_messages = _trim_history_to_budget(history_messages)
        except Exception:
            logger.exception("process_query: failed to load history for session %s", session_id)

    # ── Branch: agentic vs RAG ────────────────────────────────────────────────
    if bot_type == "agentic":
        from server.channels.agentic_loop import run_agentic_turn

        async def _noop_emit(event_type: str, data: dict) -> None:  # noqa: RUF029
            pass

        suggested_topics: list[str] = []
        action_taken: str | None = None
        sources: list[str] = []
        max_sim: float | None = None
        _skip_cache = False

        try:
            final = await run_agentic_turn(
                project_id=project_id,
                conversation_id=session_id,
                user_message=question,
                history=history_messages,
                emit=_noop_emit,
                pool=pool,
                system_prompt=system_prompt,
                model=agentic_model,
            )
            answer = final.text or fallback
        except Exception as exc:
            logger.exception(
                "process_query: agentic loop failed project=%s: %s", project_id, exc
            )
            answer = fallback

        # ── Store messages, analytics, webhooks (same as RAG path) ──────────
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        src_json = json.dumps(sources)
        msg_id = None
        if session_id:
            try:
                async with pool.acquire() as conn:
                    await conn.execute(
                        "INSERT INTO messages (session_id, role, content) VALUES ($1, 'user', $2)",
                        session_id, question,
                    )
                    _row = await conn.fetchrow(
                        "INSERT INTO messages (session_id, role, content, sources, response_time_ms)"
                        " VALUES ($1, 'assistant', $2, $3::jsonb, $4) RETURNING id",
                        session_id, answer, src_json, elapsed_ms,
                    )
                    await conn.execute(
                        "UPDATE chat_sessions SET updated_at = now() WHERE id = $1", session_id
                    )
                msg_id = _row["id"] if _row else None
            except Exception:
                logger.exception(
                    "process_query: failed to store messages for session %s", session_id
                )

        async def _log_agentic_analytics():
            try:
                async with pool.acquire() as conn:
                    await conn.execute(
                        "INSERT INTO queries "
                        "(project_id, question, answer, sources, response_time_ms, session_id, max_similarity)"
                        " VALUES ($1,$2,$3,$4::jsonb,$5,$6,$7)",
                        project_id, question, answer, src_json, elapsed_ms, session_id, None,
                    )
            except Exception:
                logger.exception(
                    "process_query: agentic analytics failed session=%s", session_id
                )

        asyncio.create_task(_log_agentic_analytics())
        await increment_query_usage(pool, owner_id)

        _wh_payload = {
            "question": question, "answer": answer, "sources": [],
            "session_id": str(session_id) if session_id else None, "confidence": 0.0,
        }
        if background_tasks is not None:
            background_tasks.add_task(
                fire_webhooks_for_trigger, pool, project_id, "on_keyword",
                _wh_payload, {"question": question},
            )
        else:
            asyncio.create_task(
                fire_webhooks_for_trigger(pool, project_id, "on_keyword",
                                          _wh_payload, {"question": question})
            )

        return {
            "answer": answer,
            "sources": sources,
            "confidence": 0.0,
            "low_confidence": False,
            "session_id": session_id,
            "message_id": msg_id,
            "suggested_topics": suggested_topics,
            "action_taken": action_taken,
            "_skip_cache": _skip_cache,
        }

    # ── Decide whether RAG retrieval is needed ────────────────────────────────
    skip_retrieval = _is_conversational(question)
    logger.info("process_query: channel=%s question=%r skip_retrieval=%s", channel, question, skip_retrieval)

    # ── Embed question (with cache) ───────────────────────────────────────────
    query_embedding = None
    if not skip_retrieval:
        _emb_key = embedding_key(question)
        query_embedding = embedding_cache.get(_emb_key)
        if query_embedding is None:
            try:
                vectors = await get_embeddings_batch([question])
                query_embedding = vectors[0] if vectors else None
                if query_embedding is not None:
                    embedding_cache.set(_emb_key, query_embedding)
            except Exception as e:
                logger.exception("process_query: embedding failed project_id=%s: %s", project_id, e)
                raise RuntimeError("AI service temporarily unavailable") from e

    # ── Retrieve relevant chunks (hybrid: vector + FTS via RRF) ──────────────
    chunks: list[str] = []
    sources: list[str] = []
    max_sim: float | None = None
    if query_embedding:
        try:
            chunks, sources, max_sim = await _retrieve_chunks_hybrid(
                pool,
                project_id,
                question,
                query_embedding,
                rag_profile["top_k"],
                settings.rag_similarity_threshold,
            )
        except Exception as e:
            logger.exception("process_query: retrieval failed project_id=%s: %s", project_id, e)

    # ── Self-Healing RAG branch (opt-in via chatbot_config.self_healing) ─────
    # Bypasses single-shot generation in favor of a LangGraph cycle that
    # retrieves, generates, critiques, and retries with a reformulated query
    # before falling back. Cannot be combined with `enable_actions` (function
    # calling); strict_mode/skip_retrieval still take precedence.
    _skip_cache = False
    if (
        cfg.get("self_healing")
        and not skip_retrieval
        and not cfg.get("enable_actions")
    ):
        from server.channels.self_healing_rag import run_self_healing_rag
        try:
            sh_result = await run_self_healing_rag(
                pool=pool,
                project_id=project_id,
                question=question,
                system_prompt=system_prompt,
                history=history_messages,
                top_k=rag_profile["top_k"],
                similarity_threshold=settings.rag_similarity_threshold,
                max_context_chars=rag_profile["max_context_chars"],
                chat_model=settings.chat_model,
                fallback_answer=fallback,
            )
            answer = sh_result["answer"]
            sources = sh_result["sources"] or sources
            suggested_topics = []
            action_taken = None
            if sh_result["halt_reason"] == "max_attempts":
                _skip_cache = True  # don't cache a fallback — docs may grow
            logger.info(
                "self_healing: project=%s attempts=%s verdict=%s halt=%s",
                project_id, sh_result["attempts"], sh_result["verdict"], sh_result["halt_reason"],
            )
        except Exception:
            logger.exception("process_query: self-healing RAG failed; using fallback")
            answer = fallback
            suggested_topics = []
            action_taken = None
            _skip_cache = True
    # ── Strict mode + no context → fallback without GPT ─────────────────────
    elif cfg.get("strict_mode") and not chunks and not skip_retrieval:
        logger.info("process_query: strict_mode=True, no chunks → using fallback")
        answer = fallback
        suggested_topics: list[str] = []
        action_taken: str | None = None
        _skip_cache = True  # don't cache: new docs may answer this question later
    else:
        # ── Build final system content ─────────────────────────────────────
        if chunks:
            context_text = "\n\n".join(chunks)
            max_chars = rag_profile["max_context_chars"]
            if len(context_text) > max_chars:
                context_text = context_text[:max_chars]
            system_content = system_prompt + "\n\nRELEVANT INFORMATION:\n" + context_text
        else:
            system_content = system_prompt

        # ── Call GPT ───────────────────────────────────────────────────────
        enable_actions = bool(cfg.get("enable_actions", False))
        messages = [
            {"role": "system", "content": system_content},
            *history_messages,
            {"role": "user", "content": question},
        ]
        suggested_topics = []
        action_taken = None

        try:
            temperature = _get_temperature(cfg)
            async_openai = AsyncOpenAI(api_key=settings.openai_api_key)

            if enable_actions:
                all_tools = await get_tools_for_project(pool, project_id)
                resp1 = await async_openai.chat.completions.create(
                    model=settings.chat_model,
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    tools=all_tools,
                    tool_choice="auto",
                )
                first_msg = resp1.choices[0].message
                tool_calls = first_msg.tool_calls or []

                if tool_calls:
                    tool_result_msgs: list[dict] = [
                        {
                            "role": "assistant",
                            "content": first_msg.content or "",
                            "tool_calls": [
                                {
                                    "id": tc.id,
                                    "type": "function",
                                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                                }
                                for tc in tool_calls
                            ],
                        }
                    ]
                    for tc in tool_calls:
                        try:
                            args = json.loads(tc.function.arguments or "{}")
                        except Exception:
                            args = {}
                        if tc.function.name.startswith("custom_"):
                            result = await execute_custom_action(pool, project_id, tc.function.name, args)
                        else:
                            result = await execute_tool(
                                tc.function.name, args, project_id, session_id, pool
                            )
                        tool_result_msgs.append({
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": json.dumps(result),
                        })
                        if tc.function.name == "suggest_related_topics":
                            suggested_topics = result.get("topics", [])
                        elif tc.function.name == "escalate_to_human":
                            action_taken = "escalated"
                        elif tc.function.name == "collect_user_info":
                            action_taken = "lead_captured"
                            # Resolve/update contact with captured info
                            _ci_args = args
                            from server.contacts import resolve_contact as _rc
                            asyncio.create_task(_rc(
                                pool,
                                project_id,
                                email=_ci_args.get("email"),
                                phone=_ci_args.get("phone"),
                                name=_ci_args.get("name"),
                                channel=channel,
                                channel_user_id=channel_user_id,
                                session_id=session_id,
                            ))

                    resp2 = await async_openai.chat.completions.create(
                        model=settings.chat_model,
                        messages=messages + tool_result_msgs,
                        max_tokens=max_tokens,
                        temperature=temperature,
                    )
                    answer = (resp2.choices[0].message.content or "").strip() or fallback
                else:
                    answer = (first_msg.content or "").strip() or fallback
            else:
                resp = await async_openai.chat.completions.create(
                    model=settings.chat_model,
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                )
                answer = (resp.choices[0].message.content or "").strip() or fallback

        except Exception as e:
            logger.exception("process_query: GPT call failed project_id=%s: %s", project_id, e)
            answer = fallback

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    src_json = json.dumps(sources)

    # ── Store messages ────────────────────────────────────────────────────────
    msg_id = None
    if session_id:
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO messages (session_id, role, content) VALUES ($1, 'user', $2)",
                    session_id, question,
                )
                row = await conn.fetchrow(
                    "INSERT INTO messages (session_id, role, content, sources, response_time_ms)"
                    " VALUES ($1, 'assistant', $2, $3::jsonb, $4) RETURNING id",
                    session_id, answer, src_json, elapsed_ms,
                )
                await conn.execute(
                    "UPDATE chat_sessions SET updated_at = now() WHERE id = $1", session_id
                )
            msg_id = row["id"] if row else None
        except Exception:
            logger.exception("process_query: failed to store messages for session %s", session_id)

    low_confidence = max_sim is not None and max_sim < 0.2

    # ── Analytics log (fire-and-forget) ──────────────────────────────────────
    async def _log_analytics():
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO queries "
                    "(project_id, question, answer, sources, response_time_ms, session_id, max_similarity)"
                    " VALUES ($1,$2,$3,$4::jsonb,$5,$6,$7)",
                    project_id, question, answer, src_json, elapsed_ms, session_id, max_sim,
                )
        except Exception:
            logger.exception("process_query: failed to log analytics for session %s", session_id)

    asyncio.create_task(_log_analytics())
    await increment_query_usage(pool, owner_id)

    # ── Fire webhooks ─────────────────────────────────────────────────────────
    _webhook_payload = {
        "question": question,
        "answer": answer,
        "sources": sources,
        "session_id": str(session_id) if session_id else None,
        "confidence": round(float(max_sim or 0.0), 3),
    }
    if background_tasks is not None:
        background_tasks.add_task(
            fire_webhooks_for_trigger, pool, project_id, "on_keyword",
            _webhook_payload, {"question": question},
        )
        if low_confidence:
            background_tasks.add_task(
                fire_webhooks_for_trigger, pool, project_id, "on_low_confidence",
                _webhook_payload, {"confidence": float(max_sim or 0.0)},
            )
    else:
        # Non-FastAPI context (e.g. Slack background task): use asyncio.create_task
        asyncio.create_task(
            fire_webhooks_for_trigger(pool, project_id, "on_keyword",
                                      _webhook_payload, {"question": question})
        )
        if low_confidence:
            asyncio.create_task(
                fire_webhooks_for_trigger(pool, project_id, "on_low_confidence",
                                          _webhook_payload, {"confidence": float(max_sim or 0.0)})
            )

    return {
        "answer": answer,
        "sources": sources,
        "confidence": round(float(max_sim or 0.0), 3),
        "low_confidence": low_confidence,
        "session_id": session_id,
        "message_id": msg_id,
        "suggested_topics": suggested_topics,
        "action_taken": action_taken,
        "_skip_cache": _skip_cache,
    }
