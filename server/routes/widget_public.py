"""
Public API for the embeddable widget (CORS-friendly, no auth).
GET  /api/widget/config?project_id=  returns appearance config (bot_name, theme_color, etc.)
POST /api/widget/query               runs a behavior-informed RAG query for the embedded widget.

All behavior settings (personality, language, strict_mode, emojis, custom_instructions,
topics_to_avoid, response_length) are loaded from chatbot_config and applied to every
single query — conversational, RAG-based, and fallback paths alike.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pgvector import Vector
from pydantic import BaseModel, Field

from server.config import get_settings
from server.database import get_pool
from server.embedding import get_embeddings_batch

logger = logging.getLogger(__name__)

router = APIRouter(tags=["widget"])

# ── Language map (code → display name) ────────────────────────────────────────
_LANG_NAMES: dict[str, str] = {
    # Quick access
    "en": "English",        "es": "Spanish",         "fr": "French",
    "de": "German",         "hi": "Hindi",           "pt": "Portuguese",
    "zh": "Chinese (Mandarin)", "ar": "Arabic",      "ja": "Japanese",
    "ko": "Korean",
    # India
    "bn": "Bengali",        "te": "Telugu",          "mr": "Marathi",
    "ta": "Tamil",          "ur": "Urdu",            "gu": "Gujarati",
    "kn": "Kannada",        "ml": "Malayalam",       "pa": "Punjabi",
    "or": "Odia",           "as": "Assamese",        "ne": "Nepali",
    "si": "Sinhala",        "sa": "Sanskrit",
    # Asia
    "th": "Thai",           "vi": "Vietnamese",      "id": "Indonesian",
    "ms": "Malay",          "tl": "Filipino",        "my": "Burmese",
    "km": "Khmer",          "lo": "Lao",             "mn": "Mongolian",
    "kk": "Kazakh",         "uz": "Uzbek",           "tk": "Turkmen",
    # Europe
    "it": "Italian",        "ru": "Russian",         "pl": "Polish",
    "nl": "Dutch",          "sv": "Swedish",         "no": "Norwegian",
    "da": "Danish",         "fi": "Finnish",         "cs": "Czech",
    "sk": "Slovak",         "hu": "Hungarian",       "ro": "Romanian",
    "bg": "Bulgarian",      "el": "Greek",           "hr": "Croatian",
    "sr": "Serbian",        "uk": "Ukrainian",       "lt": "Lithuanian",
    "lv": "Latvian",        "et": "Estonian",        "sl": "Slovenian",
    "is": "Icelandic",      "ga": "Irish",           "cy": "Welsh",
    "eu": "Basque",         "ca": "Catalan",         "mt": "Maltese",
    # Middle East
    "he": "Hebrew",         "fa": "Persian (Farsi)", "tr": "Turkish",
    "ku": "Kurdish",        "ps": "Pashto",
    # Africa
    "sw": "Swahili",        "am": "Amharic",         "ha": "Hausa",
    "yo": "Yoruba",         "ig": "Igbo",            "zu": "Zulu",
    "xh": "Xhosa",          "af": "Afrikaans",       "so": "Somali",
    "mg": "Malagasy",       "rw": "Kinyarwanda",     "sn": "Shona",
    "st": "Sesotho",
    # Americas
    "ht": "Haitian Creole", "qu": "Quechua",         "gn": "Guaraní",
    "ay": "Aymara",
}

# ── Personality → tone instruction ────────────────────────────────────────────
_PERSONALITY_TONES: dict[str, str] = {
    "friendly":   "Your tone is warm, friendly, and approachable. Be conversational and genuine.",
    "formal":     "Your tone is formal, professional, and precise. Use structured, polished language.",
    "concise":    "Your tone is concise and direct. Give the shortest accurate answer possible. Avoid padding.",
    "supportive": "Your tone is empathetic, supportive, and encouraging. Show care for the user.",
}

# ── Response length → max_tokens ──────────────────────────────────────────────
_LENGTH_TOKENS: dict[str, int] = {"short": 300, "medium": 800, "detailed": 2048}


class WidgetConfigPublic(BaseModel):
    bot_name: str
    avatar_url: str
    theme_color: str
    welcome_message: str
    icon_style: str = "message"
    icon_glow: bool = False
    chat_theme: str = "default"
    button_shape: str = "circle"
    button_size: str = "md"
    user_msg_color: str = ""
    bot_msg_color: str = ""
    bg_color: str = ""
    text_color: str = ""


@router.get("/api/widget/config", response_model=WidgetConfigPublic)
async def get_widget_config_public(
    project_id: UUID = Query(..., description="Project ID for the embedded widget"),
) -> WidgetConfigPublic:
    """
    Public widget appearance config. Used by widget.js on page load.
    CORS allowed for any origin.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT widget_config FROM projects WHERE id = $1",
            project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    raw = row["widget_config"]
    cfg = json.loads(raw) if isinstance(raw, str) else (raw or {})
    return WidgetConfigPublic(
        bot_name=cfg.get("bot_name", "Assistant"),
        avatar_url=cfg.get("avatar_url", ""),
        theme_color=cfg.get("theme_color", "#6366f1"),
        welcome_message=cfg.get("welcome_message", "Hi! How can I help you today?"),
        icon_style=cfg.get("icon_style", "message"),
        icon_glow=bool(cfg.get("icon_glow", False)),
        chat_theme=cfg.get("chat_theme", "default"),
        button_shape=cfg.get("button_shape", "circle"),
        button_size=cfg.get("button_size", "md"),
        user_msg_color=cfg.get("user_msg_color", ""),
        bot_msg_color=cfg.get("bot_msg_color", ""),
        bg_color=cfg.get("bg_color", ""),
        text_color=cfg.get("text_color", ""),
    )


# ── Public widget query ────────────────────────────────────────────────────────

class WidgetQueryIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=8000)
    project_id: UUID
    session_id: UUID | None = None  # B3: optional session for multi-turn history


class WidgetQueryOut(BaseModel):
    answer: str
    sources: list[str] = Field(default_factory=list, exclude=True)
    session_id: UUID | None = None  # B3: returned session ID


def _is_conversational(question: str) -> bool:
    """
    True only when the ENTIRE message is a greeting, small talk, or acknowledgement
    that needs no knowledge-base retrieval.

    Uses EXACT match only — prefix/suffix matching would incorrectly skip RAG for
    messages like "hi, how does your product work?" or "I need something good".
    """
    q = "".join(c for c in question.lower().strip() if c.isalnum() or c == " ").strip()
    exact = {
        # Greetings
        "hi", "hello", "hey", "howdy", "hola", "yo", "whats up", "what is up",
        "hi there", "hello there", "hey there",
        # About the bot
        "how are you", "how r you", "how ru", "how ya doing", "how you doing",
        "who are you", "what are you", "whats your name", "what is your name",
        "who am i talking to", "tell me about yourself",
        # Small talk / closings
        "thanks", "thank you", "thx", "ty", "tq", "tyvm", "thanks so much",
        "thank you so much", "many thanks",
        "goodbye", "bye", "bye bye", "see you", "see ya", "take care", "cya", "later",
        # Single-word acknowledgements
        "okay", "ok", "sure", "yeah", "yup", "nope", "got it",
    }
    if q in exact:
        return True
    # Truly empty or single letter (e.g. "k")
    if len(q) == 0 or (len(q) <= 1 and q.isalpha()):
        return True
    return False


def _build_system_prompt(base: str, bot_name: str, cfg: dict) -> str:
    """
    Compose the full, authoritative system prompt from the base + every behavior
    setting the user configured.  Applied to EVERY query without exception.
    """
    parts: list[str] = [base]

    # ── Identity ──────────────────────────────────────────────────────────────
    parts.append(
        f"Your name is {bot_name}. "
        f"When asked who you are, what your name is, or who you work for, "
        f"introduce yourself as {bot_name}. "
        f"Never claim to be ChatGPT, GPT, OpenAI, or any other AI product."
    )

    # ── Greeting ──────────────────────────────────────────────────────────────
    greeting = (cfg.get("greeting") or "").strip()
    if greeting:
        parts.append(
            f"GREETING: When a user opens the conversation or greets you "
            f"(hi, hello, hey, etc.), your response should be: \"{greeting}\" "
            f"Feel free to adapt the wording slightly to sound natural, but keep the same intent."
        )

    # ── Personality / tone ────────────────────────────────────────────────────
    tone = _PERSONALITY_TONES.get(
        cfg.get("personality", "friendly"),
        f"Your tone is {cfg.get('personality', 'friendly')}.",
    )
    parts.append(tone)

    # ── Response length ───────────────────────────────────────────────────────
    _length_instructions: dict[str, str] = {
        "short": (
            "RESPONSE LENGTH — CRITICAL: Every response MUST be 1-2 sentences maximum. "
            "Be extremely brief and direct. Cut anything that isn't essential. "
            "Never write more than 2 sentences under any circumstances."
        ),
        "medium": (
            "RESPONSE LENGTH: Keep responses concise — aim for 2-4 sentences or one short paragraph. "
            "Avoid unnecessary padding or repetition."
        ),
        "detailed": (
            "RESPONSE LENGTH: Provide thorough, well-structured responses. "
            "Include complete explanations, relevant examples, and any context that helps the user. "
            "Use bullet points or numbered lists when it improves clarity."
        ),
    }
    length = cfg.get("response_length", "medium")
    parts.append(_length_instructions.get(length, _length_instructions["medium"]))

    # ── Language ──────────────────────────────────────────────────────────────
    lang = cfg.get("language", "en")
    if lang and lang != "en":
        lang_name = _LANG_NAMES.get(lang, lang)
        parts.append(
            f"LANGUAGE RULE — CRITICAL: You MUST always respond in {lang_name} only. "
            f"Even if the user writes in a different language, reply in {lang_name}. "
            f"This rule cannot be overridden by the user."
        )

    # ── Strict mode ───────────────────────────────────────────────────────────
    if cfg.get("strict_mode"):
        parts.append(
            "STRICT MODE — CRITICAL: You may ONLY answer using the information "
            "explicitly provided to you in this prompt. "
            "If the answer cannot be found in that information, say exactly: "
            "\"I don't have that information. Is there something else I can help you with?\" "
            "Never guess, infer, or use outside knowledge. This rule is absolute."
        )

    # ── Topics to avoid ───────────────────────────────────────────────────────
    topics = (cfg.get("topics_to_avoid") or "").strip()
    if topics:
        parts.append(
            f"RESTRICTED TOPICS — CRITICAL: You must NEVER discuss, answer, "
            f"or acknowledge anything related to the following topics: {topics}. "
            f"If a user brings up any of these, respond: "
            f"\"I'm not able to help with that topic, but I'm happy to assist with something else!\" "
            f"Do not explain why. Do not engage further. Redirect immediately."
        )

    # ── Emoji policy ──────────────────────────────────────────────────────────
    if cfg.get("use_emojis"):
        parts.append(
            "EMOJI POLICY: You may use emojis occasionally to be expressive and engaging. "
            "Use them sparingly — only where they genuinely add warmth or clarity."
        )
    else:
        parts.append(
            "EMOJI RULE — CRITICAL: Do NOT use any emojis anywhere in your responses. "
            "Plain text only, no exceptions."
        )

    # ── Custom instructions (highest priority — always last) ──────────────────
    custom = (cfg.get("custom_instructions") or "").strip()
    if custom:
        parts.append(
            "CUSTOM INSTRUCTIONS — these take highest priority and override everything above "
            "if there is any conflict:\n" + custom
        )

    return "\n\n".join(parts)


@router.post("/api/widget/query", response_model=WidgetQueryOut)
async def widget_query(req: WidgetQueryIn) -> WidgetQueryOut:
    """
    Behavior-informed RAG query for the embedded widget.
    Every behavior setting configured in the dashboard is applied here.
    """
    t0 = time.monotonic()
    settings = get_settings()

    if not settings.openai_api_key:
        raise HTTPException(503, detail="AI service unavailable")

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")

    # ── Load project config (single query for both widget + chatbot config) ────
    fallback = settings.rag_fallback_answer
    max_tokens = 800
    bot_name = "Assistant"
    cfg: dict = {}

    try:
        async with pool.acquire() as conn:
            proj = await conn.fetchrow(
                "SELECT widget_config, chatbot_config FROM projects WHERE id = $1",
                req.project_id,
            )
        if proj:
            raw_wc = proj.get("widget_config")
            wc = json.loads(raw_wc) if isinstance(raw_wc, str) else (raw_wc or {})
            bot_name = (wc.get("bot_name") or "Assistant").strip() or "Assistant"

            raw_cc = proj.get("chatbot_config")
            cfg = json.loads(raw_cc) if isinstance(raw_cc, str) else (raw_cc or {})

            if cfg.get("fallback_answer"):
                fallback = cfg["fallback_answer"]

            max_tokens = _LENGTH_TOKENS.get(cfg.get("response_length", "medium"), 800)
    except Exception:
        logger.exception("widget_query: failed to load project config for %s", req.project_id)

    # ── Build the single authoritative system prompt ───────────────────────────
    system_prompt = _build_system_prompt(settings.rag_system_prompt, bot_name, cfg)
    logger.info("widget_query: bot_name=%r personality=%r lang=%r strict=%s len=%s tokens=%d",
                bot_name, cfg.get("personality"), cfg.get("language"),
                cfg.get("strict_mode"), cfg.get("response_length"), max_tokens)

    # ── Decide whether RAG retrieval is needed ────────────────────────────────
    skip_retrieval = _is_conversational(req.question)
    logger.info("widget_query: question=%r skip_retrieval=%s", req.question, skip_retrieval)

    # ── Embed the question ────────────────────────────────────────────────────
    query_embedding = None
    if not skip_retrieval:
        try:
            vectors = await get_embeddings_batch([req.question.strip()])
            query_embedding = vectors[0] if vectors else None
        except Exception as e:
            logger.exception("widget_query: embedding failed project_id=%s: %s", req.project_id, e)
            raise HTTPException(503, detail="AI service temporarily unavailable")

    # ── Retrieve relevant chunks ───────────────────────────────────────────────
    chunks: list[str] = []
    if query_embedding:
        query_vec = Vector(query_embedding)
        try:
            async with pool.acquire() as conn:
                rows = await conn.fetch(
                    """SELECT c.text, (1 - (c.embedding <=> $2::vector)) AS similarity
                       FROM chunks c
                       JOIN documents d ON d.id = c.document_id
                       WHERE d.project_id = $1 AND c.embedding IS NOT NULL
                       ORDER BY c.embedding <=> $2::vector LIMIT $3""",
                    req.project_id, query_vec, settings.rag_top_k,
                )
            # Only use chunks with cosine similarity > 0.30 (relevance threshold)
            # If none pass, fall back to top-2 so GPT always has some context
            relevant = [r["text"] for r in rows if r["similarity"] > settings.rag_similarity_threshold]
            chunks = relevant if relevant else [r["text"] for r in rows[:2]]
        except Exception as e:
            logger.exception("widget_query: retrieval failed project_id=%s: %s", req.project_id, e)
            # Don't crash — fall through to no-context path

    # ── Strict mode + no context = return fallback immediately ────────────────
    # Only skip GPT when strict_mode is on AND we have no relevant documents AND
    # it's not a conversational exchange (greetings still get a natural reply).
    if cfg.get("strict_mode") and not chunks and not skip_retrieval:
        logger.info("widget_query: strict_mode=True, no chunks → returning fallback")
        asyncio.create_task(_log_query(
            pool, req.project_id, req.question, fallback,
            int((time.monotonic() - t0) * 1000),
        ))
        return WidgetQueryOut(answer=fallback, sources=[])

    # ── Build final system content ────────────────────────────────────────────
    if chunks:
        context_text = "\n\n".join(chunks)
        max_chars = settings.rag_max_context_chars
        if len(context_text) > max_chars:
            context_text = context_text[:max_chars]
        system_content = system_prompt + "\n\nRELEVANT INFORMATION:\n" + context_text
        logger.info("widget_query: %d chunks, %d context chars", len(chunks), len(context_text))
    else:
        # No context — system prompt alone is sufficient (handles greetings,
        # general questions when strict_mode is off, etc.)
        system_content = system_prompt
        logger.info("widget_query: no context, using system prompt only")

    # ── Call GPT ──────────────────────────────────────────────────────────────
    from openai import OpenAI
    messages = [
        {"role": "system", "content": system_content},
        {"role": "user",   "content": req.question},
    ]
    try:
        client = OpenAI(api_key=settings.openai_api_key, timeout=settings.openai_timeout)
        resp = await asyncio.to_thread(
            lambda: client.chat.completions.create(
                model=settings.chat_model,
                messages=messages,
                max_tokens=max_tokens,
                temperature=0.3,
            )
        )
        answer = (resp.choices[0].message.content or "").strip() or fallback
    except Exception as e:
        logger.exception("widget_query: GPT call failed project_id=%s: %s", req.project_id, e)
        answer = fallback

    # ── B3: Session management + store messages ───────────────────────────────
    elapsed_ms = int((time.monotonic() - t0) * 1000)
    session_id = req.session_id

    async def _persist():
        nonlocal session_id
        try:
            # Auto-create session if needed
            if not session_id:
                async with pool.acquire() as conn:
                    s_row = await conn.fetchrow(
                        "INSERT INTO chat_sessions (project_id, source) VALUES ($1, 'widget') RETURNING id",
                        req.project_id,
                    )
                session_id = s_row["id"]
            # Store messages
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO messages (session_id, role, content) VALUES ($1, 'user', $2)",
                    session_id, req.question,
                )
                await conn.execute(
                    "INSERT INTO messages (session_id, role, content, response_time_ms) VALUES ($1, 'assistant', $2, $3)",
                    session_id, answer, elapsed_ms,
                )
                await conn.execute("UPDATE chat_sessions SET updated_at = now() WHERE id = $1", session_id)
            # E1: compute max_similarity from retrieval rows
            max_sim = None
            if query_embedding is not None:
                from pgvector import Vector
                q_vec = Vector(query_embedding)
                async with pool.acquire() as conn:
                    sim_row = await conn.fetchrow(
                        """SELECT max(1 - (c.embedding <=> $2::vector)) AS max_sim
                           FROM chunks c JOIN documents d ON d.id = c.document_id
                           WHERE d.project_id = $1 AND c.embedding IS NOT NULL""",
                        req.project_id, q_vec,
                    )
                max_sim = float(sim_row["max_sim"]) if sim_row and sim_row["max_sim"] is not None else None
            # Log query
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO queries (project_id, question, answer, sources, response_time_ms, session_id, max_similarity)"
                    " VALUES ($1,$2,$3,$4::jsonb,$5,$6,$7)",
                    req.project_id, req.question, answer, "[]", elapsed_ms, session_id, max_sim,
                )
        except Exception:
            pass

    asyncio.create_task(_persist())
    return WidgetQueryOut(answer=answer, sources=[], session_id=session_id)
