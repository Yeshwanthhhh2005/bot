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
import re
import threading
import time
from typing import Optional
from uuid import UUID


# Sentences the LLM sometimes appends to "be transparent" about its own
# uncertainty — meta-commentary that's appropriate for the operator's
# dashboard but NOT for the end-user chatting with the bot. The system
# prompt bans them, but the model occasionally slips one in anyway, so
# we strip them at the boundary as defence-in-depth.
_DISCLAIMER_FRAGMENTS = (
    "heads up",
    "couldn't fully ground",
    "could not fully ground",
    "couldn't ground",
    "i'm not 100",
    "im not 100",
    "i am not 100",
    "please double-check",
    "please double check",
    "please verify",
    "this might not be accurate",
    "this may not be accurate",
    "take this with a grain",
    "disclaimer:",
    "please note that this information may",
    "please note that this answer may",
)

# Match a sentence whose body contains one of the disclaimer fragments.
# Sentence boundaries = string start, period, exclamation, question mark,
# or newline. Lazy body match so we strip the minimum span needed. Wrapped
# in IGNORECASE so we catch "Heads up" / "HEADS UP" / "heads up" alike.
_SENTENCE_STRIP_RE = re.compile(
    r"(?ims)"
    r"(?:^|(?<=[.!?\n]))"            # sentence start
    r"\s*[*_>]*\s*"                  # leading markdown (italic / quote)
    r"[^.!?\n]*?("                   # sentence body LEADING the fragment, lazy
    + "|".join(re.escape(s) for s in _DISCLAIMER_FRAGMENTS)
    + r")[^.!?\n]*"                  # rest of the sentence body, GREEDY
    r"[.!?]?\s*[*_]*\s*"             # closing punctuation + markdown
)


def _strip_user_facing_disclaimers(text: str) -> str:
    """Remove any sentence containing a disclaimer fragment.

    The system prompt bans these, but the LLM still emits them sometimes
    (especially for borderline-confidence answers). We scrub them at the
    response boundary so they never reach the end-user. Owner-side
    confidence signals (low_confidence flag, analytics tier, dashboard
    'Low confidence' badge) are untouched — only the *user-facing text*
    is stripped.
    """
    if not text:
        return text
    cleaned = _SENTENCE_STRIP_RE.sub(" ", text)
    # Collapse double-spaces / leading-trailing whitespace introduced by
    # the strip. Preserve intentional newlines in markdown lists.
    cleaned = re.sub(r"[ \t]+", " ", cleaned).strip()
    return cleaned

logger = logging.getLogger(__name__)


# Module-level AsyncOpenAI client cache, keyed by api_key. Building a fresh
# AsyncOpenAI() per request pays the httpx connection-pool setup cost on
# every chat turn (~5ms wasted + a new TCP/TLS handshake on the first call).
# `server.llm_client` already does this for the agentic path; we mirror the
# pattern here so the cheap-and-frequent RAG turns get the same win.
_openai_clients_cache: dict[str, "object"] = {}
_openai_clients_lock = threading.Lock()


def _get_openai_client(api_key: str):
    """Return a cached AsyncOpenAI client for *api_key*, building one on first use.

    Threadsafe; safe to call from concurrent coroutines. Keys with empty
    strings are NOT cached (would mask a missing-key misconfiguration as a
    silent 401 on every request).
    """
    from openai import AsyncOpenAI

    key = (api_key or "").strip()
    if not key:
        raise ValueError("OPENAI_API_KEY is not set — required for chat completions")
    with _openai_clients_lock:
        client = _openai_clients_cache.get(key)
        if client is None:
            client = AsyncOpenAI(api_key=key, timeout=60.0, max_retries=2)
            _openai_clients_cache[key] = client
        return client


# Per-million USD prices for the models the RAG path actually uses. Mirrors
# the larger map in ``server.channels.agentic_loop._COST_MAP`` but kept local
# so the hot path doesn't import from agentic_loop. Keep these two in sync
# when prices change.
_RAG_COST_MAP: dict[str, dict[str, float]] = {
    "gpt-4o-mini": {"in": 0.15 / 1_000_000, "out": 0.60 / 1_000_000, "cached": 0.075 / 1_000_000},
    "gpt-4o":      {"in": 2.50 / 1_000_000, "out": 10.00 / 1_000_000, "cached": 1.25 / 1_000_000},
}

# text-embedding-3-small: $0.02 / 1M input tokens. Used to attribute the
# query-embed step's cost on RAG turns. Embedding tokens are tiny (~30 per
# query) so the contribution is in the noise, but we still record it so the
# dashboard shows a true total.
_EMBEDDING_COST_PER_TOKEN = 0.02 / 1_000_000


def _compute_rag_cost(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    cached_tokens: int = 0,
    embedding_tokens: int = 0,
) -> float:
    """Return USD spend for a single RAG turn given the model and token counts.

    Mirrors agentic_loop._estimate_cost but trimmed to the RAG path's two
    supported models. Unknown models fall back to gpt-4o-mini pricing so
    we never emit None / 0 silently (cost dashboards then under-count).
    """
    rates = _RAG_COST_MAP.get(model) or _RAG_COST_MAP["gpt-4o-mini"]
    uncached_in = max(0, prompt_tokens - cached_tokens)
    return (
        rates["in"] * uncached_in
        + rates["cached"] * cached_tokens
        + rates["out"] * completion_tokens
        + _EMBEDDING_COST_PER_TOKEN * embedding_tokens
    )


async def _log_query_analytics(
    pool,
    *,
    project_id: UUID,
    question: str,
    answer: str,
    sources_json: str,
    response_time_ms: int,
    session_id: UUID | None,
    max_similarity: float | None,
    tier: str,
    model: str | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    cached_tokens: int | None = None,
    cost_usd: float | None = None,
) -> None:
    """Insert the per-turn analytics row, including token + cost telemetry.

    Designed to be called via ``asyncio.create_task`` so the chat response
    isn't blocked on the write. Never raises — failures are logged and
    swallowed.
    """
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO queries
                       (project_id, question, answer, sources, response_time_ms,
                        session_id, max_similarity, tier, model,
                        prompt_tokens, completion_tokens, cached_tokens, cost_usd)
                   VALUES ($1, $2, $3, $4::jsonb, $5, $6, $7, $8, $9,
                           $10, $11, $12, $13)""",
                project_id, question, answer, sources_json, response_time_ms,
                session_id, max_similarity, tier, model,
                prompt_tokens, completion_tokens, cached_tokens, cost_usd,
            )
    except Exception:
        logger.exception(
            "_log_query_analytics: insert failed project=%s session=%s tier=%s",
            project_id, session_id, tier,
        )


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
    """Map a channel conversation to a BotPlexus session, creating one if needed."""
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


_VOICE_TONE_LINE = {
    "friendly": "Speak warmly and conversationally.",
    "professional": "Speak with calm, polished professionalism.",
    "concise": "Answer in as few words as the question allows; lead with the answer.",
    "empathetic": "Acknowledge how the customer feels before helping.",
}


def _voice_directive(tone: Optional[str]) -> str:
    """Extra system-prompt lines when the answer will be spoken on a call."""
    line = _VOICE_TONE_LINE.get((tone or "friendly").lower(), _VOICE_TONE_LINE["friendly"])
    return (
        "\n\nVOICE MODE — your reply is spoken aloud on a phone-style call:\n"
        "- Keep it to 1-3 short sentences. Lead with the answer.\n"
        "- Plain spoken language only: no markdown, no bullet lists, no code, no URLs.\n"
        "- If the answer needs a link or long detail, say so briefly and offer to send it in chat.\n"
        f"- {line}"
    )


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
    voice_mode: bool = False,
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
        plan_includes_history,
        MULTILANG_PLAN_IDS,
    )
    from server.webhooks import fire_webhooks_for_trigger
    from server.cache import (
        embedding_cache, embedding_key,
        query_cache, query_cache_key, cfg_hash_for_cache,
    )
    from server.canned_answers import (
        lookup_specific_answer, lookup_quick_question_answer,
    )
    from server.routes.widget_public import (
        _build_system_prompt,
        _language_directive,
        _get_temperature,
        _retrieve_chunks_hybrid,
        _trim_history_to_budget,
        _project_has_training_data,
        _notify_untrained_owner,
        UNTRAINED_REPLY,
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
    vc: dict = {}
    bot_type = "rag_faq"
    agentic_model = "gpt-4o"

    try:
        async with pool.acquire() as conn:
            proj = await conn.fetchrow(
                "SELECT widget_config, chatbot_config, voice_config, bot_type, agentic_model FROM projects WHERE id = $1",
                project_id,
            )
        if proj:
            raw_wc = proj.get("widget_config")
            wc = json.loads(raw_wc) if isinstance(raw_wc, str) else (raw_wc or {})
            bot_name = (wc.get("bot_name") or "Assistant").strip() or "Assistant"

            raw_cc = proj.get("chatbot_config")
            cfg = json.loads(raw_cc) if isinstance(raw_cc, str) else (raw_cc or {})

            raw_vc = proj.get("voice_config")
            vc = json.loads(raw_vc) if isinstance(raw_vc, str) else (raw_vc or {})

            if cfg.get("fallback_answer"):
                fallback = cfg["fallback_answer"]

            max_tokens = max_tokens_for(rag_profile, cfg.get("response_length", "medium"))
            bot_type = (proj.get("bot_type") or "rag_faq")
            agentic_model = (proj.get("agentic_model") or "gpt-4o")
    except Exception:
        logger.exception("process_query: failed to load project config for %s", project_id)

    # Non-English bot reply language is a top-tier feature (Standard and above).
    # Lower plans (and any stale/downgraded config) always reply in English.
    if (cfg.get("language") or "en") != "en" and (_plan.get("id") or "free").lower() not in MULTILANG_PLAN_IDS:
        cfg["language"] = "en"

    # ── Build system prompt ──────────────────────────────────────────────────
    # For pure small-talk ("hi", "thanks", "bye") we use a minimal one-line
    # prompt — saves ~700–1,200 tokens per query that would otherwise carry
    # the full identity/tone/length/handoff config for no benefit.
    #
    # IMPORTANT: identity questions ("who are you?", "what's your name?") are
    # classified as small-talk too — but answering them generically here means
    # the operator's role_description gets ignored on the most visible turn
    # of the whole conversation. So when a role_description is set, fold it
    # into the small-talk prompt. Still much shorter than the full system
    # prompt, so the token savings mostly hold.
    _is_smalltalk = _is_conversational(question)
    if _is_smalltalk:
        _bot_label = bot_name or "Assistant"
        _role_desc = (cfg.get("role_description") or "").strip()
        if _role_desc:
            # Cap at 1500 chars defensively — matches _safe_for_prompt's
            # ceiling so a runaway role description can't blow the small-talk
            # path's cache key out of proportion.
            _role_desc = _role_desc[:1500]
            system_prompt = (
                f"You are {_bot_label}. Reply briefly and warmly.\n\n"
                "ROLE (always follow this, even on small-talk turns):\n"
                f"{_role_desc}\n\n"
                "If the user asked who you are or what you do, answer per "
                "the ROLE above, not as a generic AI assistant."
                + _language_directive(cfg)
            )
        else:
            system_prompt = (
                f"You are {_bot_label}. Reply briefly and warmly. "
                "If the user asked who you are, say you're an assistant for this company."
                + _language_directive(cfg)
            )
    else:
        system_prompt = _build_system_prompt(settings.rag_system_prompt, bot_name, cfg)

    # Voice mode: the answer will be spoken aloud on a call, so steer the model
    # toward short, plainly-spoken replies (and the operator's chosen tone).
    if voice_mode:
        system_prompt = system_prompt + _voice_directive(vc.get("tone"))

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

    # ── Untrained-bot guard (no RAG, no LLM, no quota) ───────────────────────
    # A non-agentic bot with no knowledge base must never reach the LLM, or it
    # hallucinates. Return a fixed backend reply and nudge the owner (≤1/day) to
    # add training data. Placed after session creation so the chat still gets a
    # valid session_id, but before any retrieval / model call.
    if bot_type != "agentic" and not await _project_has_training_data(pool, project_id):
        if background_tasks is not None:
            background_tasks.add_task(_notify_untrained_owner, pool, project_id)
        else:
            asyncio.create_task(_notify_untrained_owner(pool, project_id))
        return {
            "answer": UNTRAINED_REPLY,
            "sources": [],
            "confidence": 0.0,
            "low_confidence": True,
            "session_id": session_id,
            "message_id": None,
            "suggested_topics": [],
            "action_taken": None,
            "_skip_cache": True,
        }

    # ── Load conversation history (last 10 messages = 5 turns) ──────────────
    # Bumped from 6→10 because real customer conversations often run longer
    # than 3 turns (greeting → question → follow-up → "tell me more" →
    # another question). _trim_history_to_budget caps total tokens, so
    # raising the row limit costs little — long-message turns still get
    # truncated to fit the context budget.
    # Conversation memory (last 5 pairs) — Standard plan and above only. Lower
    # plans get no history; each message is handled in isolation. Gated
    # server-side so it can't be bypassed from the client.
    history_messages: list[dict] = []
    if session_id and await plan_includes_history(pool, owner_id):
        try:
            async with pool.acquire() as conn:
                hist = await conn.fetch(
                    "SELECT role, content FROM messages WHERE session_id = $1 "
                    "ORDER BY created_at DESC LIMIT 10",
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

        # Agentic turns also log to ``agentic_turns`` (turn_id, tokens, cost)
        # via run_agentic_turn. We mirror the totals into ``queries`` so the
        # cost dashboard can roll up across all paths from one table.
        _agentic_prompt = getattr(final, "prompt_tokens", 0) or 0
        _agentic_completion = getattr(final, "completion_tokens", 0) or 0
        _agentic_cached = getattr(final, "cached_tokens", 0) or 0
        _agentic_cost = float(getattr(final, "estimated_cost_usd", 0.0) or 0.0)
        asyncio.create_task(_log_query_analytics(
            pool,
            project_id=project_id,
            question=question,
            answer=answer,
            sources_json=src_json,
            response_time_ms=elapsed_ms,
            session_id=session_id,
            max_similarity=None,
            tier="agentic",
            model=agentic_model,
            prompt_tokens=_agentic_prompt or None,
            completion_tokens=_agentic_completion or None,
            cached_tokens=_agentic_cached or None,
            cost_usd=_agentic_cost or None,
        ))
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
    # Reuse the small-talk classification from above (set when building the
    # minimal system prompt) — no need to recompute.
    skip_retrieval = _is_smalltalk
    logger.info("process_query: channel=%s question=%r skip_retrieval=%s", channel, question, skip_retrieval)

    # ── Zero-LLM small-talk short-circuit ─────────────────────────────────────
    # Curated reply table at server/small_talk.py handles greetings, thanks,
    # how-are-you, identity questions, reactions ("woah amazing"),
    # acknowledgements ("okay i get it"), frustration, etc. with hand-
    # written responses (random pick per category, so it doesn't feel
    # canned). No LLM tokens spent. Always try the matcher — _is_smalltalk
    # only catches classic greetings, so gating on it would skip the new
    # reaction / acknowledgement / uncertain-user categories.
    try:
        from server.small_talk import match_small_talk
        st_reply = match_small_talk(question, bot_name)
    except Exception:
        logger.exception("process_query: small_talk lookup failed")
        st_reply = None
    if st_reply is not None:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        msg_id = None
        if session_id:
            try:
                async with pool.acquire() as conn:
                    await conn.execute(
                        "INSERT INTO messages (session_id, role, content) VALUES ($1, 'user', $2)",
                        session_id, question,
                    )
                    _row = await conn.fetchrow(
                        "INSERT INTO messages (session_id, role, content, response_time_ms)"
                        " VALUES ($1, 'assistant', $2, $3) RETURNING id",
                        session_id, st_reply, elapsed_ms,
                    )
                    await conn.execute(
                        "UPDATE chat_sessions SET updated_at = now() WHERE id = $1", session_id,
                    )
                msg_id = _row["id"] if _row else None
            except Exception:
                logger.exception(
                    "process_query: failed to store small-talk turn for session %s",
                    session_id,
                )
        asyncio.create_task(_log_query_analytics(
            pool, project_id=project_id, question=question, answer=st_reply,
            sources_json=json.dumps([]), response_time_ms=elapsed_ms,
            session_id=session_id, max_similarity=None, tier="small_talk",
            model=None, prompt_tokens=None, completion_tokens=None,
            cached_tokens=None, cost_usd=0.0,
        ))
        try:
            await increment_query_usage(pool, owner_id)
        except Exception:
            logger.exception("process_query: small-talk usage increment failed")
        logger.info("process_query: SMALL_TALK matched project=%s", project_id)
        return {
            "answer": st_reply,
            "sources": [],
            "confidence": 1.0,
            "low_confidence": False,
            "session_id": session_id,
            "message_id": msg_id,
            "suggested_topics": [],
            "action_taken": None,
            "_canned_source": "small_talk",
            "_skip_cache": True,
        }

    # ── Canned-answer short-circuit ────────────────────────────────────────────
    # Priority: Specific Questions (with variants + fuzzy matching) →
    # Quick Questions with a hardcoded answer (exact match). On a hit we
    # skip the LLM entirely, persist the user + canned-assistant messages
    # to the session, bill one query, and return.
    #
    # Small-talk and agentic bots bypass this — small-talk answers wouldn't
    # match canned text anyway, and agentic flows expect tool-mediated
    # responses.
    if not _is_smalltalk:
        try:
            canned = await lookup_specific_answer(pool, project_id, question)
            if canned is None:
                canned = lookup_quick_question_answer(cfg, question)
        except Exception:
            logger.exception("process_query: canned-answer lookup failed")
            canned = None

        if canned is not None:
            answer = canned["answer"]
            action_taken = None
            suggested_topics: list[str] = []
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            msg_id = None
            sources: list[str] = []
            if session_id:
                try:
                    src_json = json.dumps(sources)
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
                        "process_query: failed to store canned messages for session %s",
                        session_id,
                    )

            # Analytics + usage. Canned answers still count as a query so
            # the user sees usage move and we have visibility on which
            # questions are short-circuiting via the canned path. ``tier``
            # records which sub-source matched ('specific' vs 'quick_q')
            # so the dashboard can show what's deflecting traffic.
            _canned_tier = f"canned_{canned.get('source', 'unknown')}"
            asyncio.create_task(_log_query_analytics(
                pool,
                project_id=project_id,
                question=question,
                answer=answer,
                sources_json=json.dumps(sources),
                response_time_ms=elapsed_ms,
                session_id=session_id,
                max_similarity=None,
                tier=_canned_tier,
                model=None,
                prompt_tokens=None,
                completion_tokens=None,
                cached_tokens=None,
                cost_usd=0.0,  # zero, not NULL — canned really is free
            ))
            try:
                await increment_query_usage(pool, owner_id)
            except Exception:
                logger.exception("process_query: canned usage increment failed")

            logger.info(
                "process_query: CANNED answer matched source=%s project=%s",
                canned.get("source"), project_id,
            )
            return {
                "answer": answer,
                "sources": sources,
                "confidence": 1.0,
                "low_confidence": False,
                "session_id": session_id,
                "message_id": msg_id,
                "suggested_topics": suggested_topics,
                "action_taken": action_taken,
                "_canned_source": canned.get("source"),
                # Don't cache canned hits — they're already O(ms) and the
                # operator can edit them at any time.
                "_skip_cache": True,
            }

    # ── Response cache lookup ─────────────────────────────────────────────────
    # Key includes the project, the question, the last 2 user turns (so
    # follow-ups like "tell me more" cache distinctly), and a hash of the
    # behavior config that affects answers. The cache is invalidated by
    # _embed_document_task on doc upload (see documents.py:adelete_prefix).
    # Small-talk and strict-mode no-context are *not* cached — both can flip
    # depending on docs uploaded between requests.
    _cfg_hash = cfg_hash_for_cache(cfg)
    _cache_key = query_cache_key(
        str(project_id), question,
        history_messages=history_messages, cfg_hash=_cfg_hash,
    )
    # Short reactive messages ("okay i get it", "great", "what?", "ohhh
    # affordable") would otherwise pick up the previous turn's full pitch
    # from the cache because the cache key blends history hash. Skip
    # caching for anything ≤ 30 chars — they're cheap to re-generate and
    # never deserve a recycled long answer.
    _is_short_input = len(question.strip()) <= 30
    if not _is_smalltalk and not _is_short_input and bot_type != "agentic":
        cached = await query_cache.aget(_cache_key)
        if cached is not None:
            # Persist the user + assistant messages into the *current* session
            # so conversation continuity isn't broken by the cache hit. Also
            # bill the user (they got value out of the cached answer).
            cached_answer = cached.get("answer", "")
            cached_sources_json = json.dumps(cached.get("sources") or [])
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            msg_id = None
            if session_id and cached_answer:
                try:
                    async with pool.acquire() as conn:
                        await conn.execute(
                            "INSERT INTO messages (session_id, role, content) VALUES ($1, 'user', $2)",
                            session_id, question,
                        )
                        _row = await conn.fetchrow(
                            "INSERT INTO messages (session_id, role, content, sources, response_time_ms)"
                            " VALUES ($1, 'assistant', $2, $3::jsonb, $4) RETURNING id",
                            session_id, cached_answer, cached_sources_json, elapsed_ms,
                        )
                        await conn.execute(
                            "UPDATE chat_sessions SET updated_at = now() WHERE id = $1", session_id
                        )
                    msg_id = _row["id"] if _row else None
                except Exception:
                    logger.exception("process_query: cache-hit message write failed")
            try:
                await increment_query_usage(pool, owner_id)
            except Exception:
                logger.exception("process_query: cache-hit usage increment failed")
            # Log the cache hit so the dashboard can show what % of traffic
            # the response cache is deflecting. cost is exactly 0 — the cache
            # served the answer without any LLM round-trip.
            asyncio.create_task(_log_query_analytics(
                pool,
                project_id=project_id,
                question=question,
                answer=cached_answer,
                sources_json=cached_sources_json,
                response_time_ms=elapsed_ms,
                session_id=session_id,
                max_similarity=None,
                tier="cache_hit",
                model=None,
                cost_usd=0.0,
            ))
            return {
                **cached,
                "session_id": session_id,
                "message_id": msg_id,
                "_cache_hit": True,
            }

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
        # ── Cache-friendly layout: keep the system prompt prefix STABLE so
        # OpenAI auto-caching (≥1024 tokens of identical prefix) kicks in.
        # RAG context goes inside the final user message instead of being
        # appended to the system prompt, where it would change per-query and
        # invalidate the cache.
        if chunks:
            context_text = "\n\n".join(chunks)
            max_chars = rag_profile["max_context_chars"]
            if len(context_text) > max_chars:
                context_text = context_text[:max_chars]
            # Inline identifier rewrite: 'NPT 4' / 'npt-4' inside the question
            # are replaced with the canonical 'NPT-004' that matches the docs.
            # An alias HINT alone (parenthetical "user means NPT-004") wasn't
            # reliable — gpt-4o-mini at temperature 0.6 ignored it ~30% of the
            # time and replied "I don't have info on NPT 4". Substituting the
            # question text itself removes the ambiguity: the LLM only sees
            # the canonical form that appears in its context window. Gated on
            # the canonical form actually existing in the context so we never
            # invent aliases.
            from server.routes.widget_public import (
                _normalize_identifiers_in_text,
            )
            _q_for_llm, _subs = _normalize_identifiers_in_text(
                question, context_text.lower()
            )
            user_content = (
                "RELEVANT INFORMATION:\n"
                f"{context_text}\n\n"
                f"QUESTION: {_q_for_llm}"
            )
            if _subs:
                logger.debug(
                    "process_query: identifier rewrite %s", _subs
                )
        else:
            user_content = question

        # ── Call GPT ───────────────────────────────────────────────────────
        # enable_actions defaults OFF: the built-in tool catalog adds ~340
        # tokens per request; only opt in when the project actually uses tools.
        enable_actions = bool(cfg.get("enable_actions", False))
        messages = [
            {"role": "system", "content": system_prompt},
            *history_messages,
            {"role": "user", "content": user_content},
        ]
        suggested_topics = []
        action_taken = None
        # Token accumulators — summed across both completion calls when
        # enable_actions does a tool round-trip. Stay at 0 when the GPT call
        # raises and we fall through to the fallback string.
        _rag_prompt_tokens = 0
        _rag_completion_tokens = 0
        _rag_cached_tokens = 0

        def _accumulate_usage(resp) -> None:
            nonlocal _rag_prompt_tokens, _rag_completion_tokens, _rag_cached_tokens
            usage = getattr(resp, "usage", None)
            if not usage:
                return
            _rag_prompt_tokens += int(getattr(usage, "prompt_tokens", 0) or 0)
            _rag_completion_tokens += int(getattr(usage, "completion_tokens", 0) or 0)
            details = getattr(usage, "prompt_tokens_details", None)
            if details:
                _rag_cached_tokens += int(getattr(details, "cached_tokens", 0) or 0)

        try:
            temperature = _get_temperature(cfg)
            # Module-level client cache: skips httpx pool setup on hot paths.
            async_openai = _get_openai_client(settings.openai_api_key)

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
                _accumulate_usage(resp1)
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
                    _accumulate_usage(resp2)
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
                _accumulate_usage(resp)
                answer = (resp.choices[0].message.content or "").strip() or fallback

        except Exception as e:
            logger.exception("process_query: GPT call failed project_id=%s: %s", project_id, e)
            answer = fallback

    # Strip any owner-facing disclaimers the LLM appended despite the
    # prompt ban ("Heads up — ...", "please double-check", etc.). The
    # low_confidence flag below still drives owner-side analytics.
    answer = _strip_user_facing_disclaimers(answer)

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

    # ── Decide which pipeline branch this turn actually went through ──────
    # The tier label drives the cost dashboard's "where is spend coming from"
    # rollup. Mutually exclusive — set by the first matching condition.
    if cfg.get("self_healing") and not skip_retrieval and not cfg.get("enable_actions"):
        _tier_label = "self_healing"
    elif cfg.get("strict_mode") and not chunks and not skip_retrieval:
        _tier_label = "strict_fallback"
    elif skip_retrieval:
        _tier_label = "smalltalk"
    elif rag_profile.get("top_k", 0) >= 12:
        _tier_label = "rag_higher"
    else:
        _tier_label = "rag_lower"

    # Embedding cost: ~30 tokens per query × $0.02/M. Only paid when we
    # actually called the embedding model (skipped for small-talk).
    _embedding_tokens = 0 if skip_retrieval else max(len(question) // 4, 10)
    _rag_cost = None
    if _rag_prompt_tokens > 0 or _rag_completion_tokens > 0:
        _rag_cost = _compute_rag_cost(
            settings.chat_model,
            _rag_prompt_tokens,
            _rag_completion_tokens,
            _rag_cached_tokens,
            _embedding_tokens,
        )
    elif _tier_label == "strict_fallback":
        # Embedded the query but never hit the LLM — record the embed cost.
        _rag_cost = _EMBEDDING_COST_PER_TOKEN * _embedding_tokens

    asyncio.create_task(_log_query_analytics(
        pool,
        project_id=project_id,
        question=question,
        answer=answer,
        sources_json=src_json,
        response_time_ms=elapsed_ms,
        session_id=session_id,
        max_similarity=max_sim,
        tier=_tier_label,
        model=settings.chat_model if _rag_prompt_tokens > 0 else None,
        prompt_tokens=_rag_prompt_tokens or None,
        completion_tokens=_rag_completion_tokens or None,
        cached_tokens=_rag_cached_tokens or None,
        cost_usd=_rag_cost,
    ))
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

    result = {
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

    # Save into the response cache so identical follow-ups (same question +
    # same last-2-user-turns + same cfg) skip the whole RAG pipeline. We
    # explicitly do NOT cache: low-confidence fallbacks (the doc set may
    # grow), action-bearing turns (lead capture, escalation), or anything
    # the inner flow marked _skip_cache=True (e.g. self-healing fallbacks).
    if (
        not _skip_cache
        and not low_confidence
        and not action_taken
        and not _is_short_input   # mirror the lookup guard above
        and answer
        and answer != fallback
    ):
        try:
            # The cached payload is what we return next time — strip session_id
            # and message_id so the cache hit gets the session that was
            # actually active at hit time, not the original miss's session.
            _cacheable = {**result, "session_id": None, "message_id": None}
            await query_cache.aset(_cache_key, _cacheable)
        except Exception:
            logger.exception("process_query: response cache write failed")
    return result
