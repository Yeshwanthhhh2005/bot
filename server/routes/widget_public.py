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
import re
import time
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI
from pgvector import Vector
from pydantic import BaseModel, Field

from server.cache import (
    embedding_cache,
    embedding_key,
    query_cache,
    query_cache_key,
    widget_config_cache,
)
from server.config import get_settings
from server.database import get_pool
from server.embedding import get_embeddings_batch

async_openai = AsyncOpenAI()

# ── Per-IP rate limit for /api/widget/query: 10 req/min ───────────────────────
_WIDGET_RPM = 10
_widget_ip_counts: dict[tuple[str, int], int] = {}
_widget_ip_last_clean: float = 0.0


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return (request.client.host if request.client else None) or "unknown"


def _widget_rate_limit_exceeded(ip: str) -> bool:
    """Return True and increment counter, or return True if limit exceeded."""
    global _widget_ip_last_clean
    now = time.time()
    bucket = int(now // 60)
    key = (ip, bucket)
    count = _widget_ip_counts.get(key, 0)
    if count >= _WIDGET_RPM:
        return True
    _widget_ip_counts[key] = count + 1
    # Cleanup stale buckets every 60 s
    if now - _widget_ip_last_clean > 60:
        _widget_ip_last_clean = now
        cutoff = bucket - 1
        stale = [k for k in list(_widget_ip_counts) if k[1] < cutoff]
        for k in stale:
            del _widget_ip_counts[k]
    return False


def _strip_html(text: str) -> str:
    """Remove HTML tags from text to prevent prompt injection / XSS."""
    return re.sub(r"<[^>]+>", "", text)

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

# ── Welcome message translation ───────────────────────────────────────────────
# In-memory cache: (welcome_message, language_code) → translated string
_welcome_translation_cache: dict[tuple[str, str], str] = {}


async def _translate_welcome(message: str, lang_code: str) -> str:
    """Translate welcome_message to the configured language using OpenAI.
    Results are cached in-memory so OpenAI is only called once per unique (message, lang) pair.
    Falls back to the original message on any error.
    """
    if not message or lang_code == "en":
        return message
    cache_key = (message, lang_code)
    if cache_key in _welcome_translation_cache:
        return _welcome_translation_cache[cache_key]
    settings = get_settings()
    if not settings.openai_api_key:
        return message
    lang_name = _LANG_NAMES.get(lang_code, lang_code)
    try:
        from openai import AsyncOpenAI
        client = AsyncOpenAI(api_key=settings.openai_api_key, timeout=15)
        resp = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": (
                    f"Translate the following chat greeting message into {lang_name}. "
                    "Output only the translated text, nothing else. "
                    "Keep it natural, warm, and concise — matching the tone of the original."
                )},
                {"role": "user", "content": message},
            ],
            max_tokens=200,
            temperature=0.3,
        )
        translated = (resp.choices[0].message.content or "").strip()
        if translated:
            _welcome_translation_cache[cache_key] = translated
            return translated
    except Exception:
        logger.exception("_translate_welcome: failed for lang=%s", lang_code)
    return message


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
    cache_key = str(project_id)
    cached = widget_config_cache.get(cache_key)
    if cached is not None:
        return cached

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT widget_config, chatbot_config FROM projects WHERE id = $1",
            project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    raw = row["widget_config"]
    cfg = json.loads(raw) if isinstance(raw, str) else (raw or {})

    raw_cc = row["chatbot_config"]
    cc = json.loads(raw_cc) if isinstance(raw_cc, str) else (raw_cc or {})
    lang = (cc.get("language") or "en").strip() or "en"

    welcome_raw = cfg.get("welcome_message", "Hi! How can I help you today?")
    welcome_message = await _translate_welcome(welcome_raw, lang)

    result = WidgetConfigPublic(
        bot_name=cfg.get("bot_name", "Assistant"),
        avatar_url=cfg.get("avatar_url", ""),
        theme_color=cfg.get("theme_color", "#6366f1"),
        welcome_message=welcome_message,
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
    widget_config_cache.set(cache_key, result)
    return result


# ── Public widget query ────────────────────────────────────────────────────────

class WidgetQueryIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    project_id: UUID
    session_id: UUID | None = None  # B3: optional session for multi-turn history


class WidgetQueryOut(BaseModel):
    answer: str
    sources: list[str] = Field(default_factory=list, exclude=True)
    session_id: UUID | None = None  # B3: returned session ID
    message_id: UUID | None = None  # for feedback buttons in widget.js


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


async def _retrieve_chunks_hybrid(
    pool,
    project_id,
    question: str,
    query_embedding: list[float],
    top_k: int,
    similarity_threshold: float,
) -> tuple[list[str], list[str]]:
    """
    Hybrid retrieval: vector similarity + full-text search combined via Reciprocal Rank Fusion.

    Falls back to vector-only when full-text returns no results or the TSV column
    is not yet present (e.g. old schema without the Phase 6 migration).
    """
    from pgvector import Vector as _Vec
    query_vec = _Vec(query_embedding)
    k = 60  # RRF constant

    # ── Vector search ─────────────────────────────────────────────────────────
    vec_rows: list = []
    try:
        async with pool.acquire() as conn:
            vec_rows = await conn.fetch(
                """SELECT c.text, d.filename,
                          (1 - (c.embedding <=> $2::vector)) AS similarity
                   FROM chunks c
                   JOIN documents d ON d.id = c.document_id
                   WHERE d.project_id = $1 AND c.embedding IS NOT NULL
                   ORDER BY c.embedding <=> $2::vector LIMIT $3""",
                project_id, query_vec, top_k,
            )
    except Exception:
        logger.exception("_retrieve_chunks_hybrid: vector search failed")

    # ── Full-text search (may not exist if migration hasn't run yet) ──────────
    fts_rows: list = []
    try:
        async with pool.acquire() as conn:
            fts_rows = await conn.fetch(
                """SELECT c.text, d.filename,
                          ts_rank(c.tsv, plainto_tsquery('english', $1)) AS text_rank
                   FROM chunks c
                   JOIN documents d ON d.id = c.document_id
                   WHERE d.project_id = $2
                     AND c.tsv @@ plainto_tsquery('english', $1)
                   ORDER BY text_rank DESC LIMIT 6""",
                question, project_id,
            )
    except Exception:
        # TSV column may not exist yet — silently fall back to vector-only
        pass

    # ── Fall back to vector-only when FTS returns nothing ────────────────────
    if not fts_rows:
        relevant = [r for r in vec_rows if r["similarity"] > similarity_threshold]
        to_use = relevant if relevant else list(vec_rows[:2])
        chunks = [r["text"] for r in to_use]
        sources = list(dict.fromkeys(r["filename"] or "document" for r in to_use))
        return chunks, sources

    # ── Reciprocal Rank Fusion ────────────────────────────────────────────────
    # Build text→rank maps (1-based)
    vec_rank: dict[str, int] = {r["text"]: i + 1 for i, r in enumerate(vec_rows)}
    fts_rank: dict[str, int] = {r["text"]: i + 1 for i, r in enumerate(fts_rows)}

    # Collect all unique chunk texts with their source filename
    all_texts: dict[str, str] = {}
    for r in vec_rows:
        all_texts[r["text"]] = r["filename"] or "document"
    for r in fts_rows:
        all_texts[r["text"]] = r["filename"] or "document"

    _MISSING = 100  # rank assigned when a chunk appears in only one result set
    scored = sorted(
        all_texts.keys(),
        key=lambda t: (
            1.0 / (k + vec_rank.get(t, _MISSING)) +
            1.0 / (k + fts_rank.get(t, _MISSING))
        ),
        reverse=True,
    )

    to_use = scored[:top_k]
    chunks = list(to_use)
    sources = list(dict.fromkeys(all_texts[t] for t in to_use))
    return chunks, sources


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
async def widget_query(request: Request, req: WidgetQueryIn) -> WidgetQueryOut:
    """
    Behavior-informed RAG query for the embedded widget.
    Every behavior setting configured in the dashboard is applied here.
    """
    # ── Per-IP rate limit (10 req/min) ────────────────────────────────────────
    ip = _client_ip(request)
    if _widget_rate_limit_exceeded(ip):
        raise HTTPException(429, detail="Rate limit exceeded")

    t0 = time.monotonic()
    settings = get_settings()

    if not settings.openai_api_key:
        raise HTTPException(503, detail="AI service unavailable")

    # ── Strip HTML from question before any further processing ────────────────
    clean_question = _strip_html(req.question).strip()
    if not clean_question:
        raise HTTPException(400, detail="Question must not be empty after sanitisation")

    # ── Query cache: skip full RAG pipeline for repeated questions ────────────
    _qcache_key = query_cache_key(str(req.project_id), clean_question)
    _cached_out = query_cache.get(_qcache_key)
    if _cached_out is not None:
        # Still need a session — use the one from cache or create fresh
        return _cached_out

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")

    # ── Per-project monthly query budget check ────────────────────────────────
    try:
        async with pool.acquire() as conn:
            budget_row = await conn.fetchrow(
                """
                SELECT COALESCE(pl.query_limit, 500) AS query_limit,
                       COALESCE(ut.query_count, 0)   AS query_count
                FROM   projects proj
                LEFT JOIN users u          ON u.id = proj.user_id
                LEFT JOIN subscriptions s  ON s.user_id = u.id AND s.status = 'active'
                LEFT JOIN plans pl         ON pl.id = COALESCE(s.plan_id, 'free')
                LEFT JOIN usage_tracking ut
                       ON ut.user_id = u.id
                      AND ut.month = to_char(now(), 'YYYY-MM')
                WHERE  proj.id = $1
                """,
                req.project_id,
            )
        if budget_row and budget_row["query_count"] >= budget_row["query_limit"]:
            raise HTTPException(402, detail="Query limit reached for this plan")
    except HTTPException:
        raise
    except Exception:
        logger.exception("widget_query: budget check failed for project %s", req.project_id)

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

    # ── B3: Session management (before GPT call so history can be loaded) ───────
    session_id = req.session_id
    if session_id:
        try:
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT id FROM chat_sessions WHERE id = $1 AND project_id = $2",
                    session_id, req.project_id,
                )
            if not row:
                session_id = None  # stale/invalid — will create a new one below
        except Exception:
            logger.exception("widget_query: failed to validate session_id %s", session_id)
            session_id = None

    if not session_id:
        try:
            async with pool.acquire() as conn:
                s_row = await conn.fetchrow(
                    "INSERT INTO chat_sessions (project_id, source) VALUES ($1, 'widget') RETURNING id",
                    req.project_id,
                )
            session_id = s_row["id"]
        except Exception:
            logger.exception("widget_query: failed to create session for project %s", req.project_id)

    # ── Load conversation history (last 10 messages) ──────────────────────────
    history_messages: list[dict] = []
    if session_id:
        try:
            async with pool.acquire() as conn:
                hist = await conn.fetch(
                    "SELECT role, content FROM messages WHERE session_id = $1 ORDER BY created_at DESC LIMIT 10",
                    session_id,
                )
            for r in reversed(hist):
                history_messages.append({"role": "user" if r["role"] == "user" else "assistant", "content": r["content"]})
        except Exception:
            logger.exception("widget_query: failed to load history for session %s", session_id)

    # ── Decide whether RAG retrieval is needed ────────────────────────────────
    skip_retrieval = _is_conversational(clean_question)
    logger.info("widget_query: question=%r skip_retrieval=%s", clean_question, skip_retrieval)

    # ── Embed the question (with cache) ──────────────────────────────────────
    query_embedding = None
    if not skip_retrieval:
        _emb_key = embedding_key(clean_question)
        query_embedding = embedding_cache.get(_emb_key)
        if query_embedding is None:
            try:
                vectors = await get_embeddings_batch([clean_question])
                query_embedding = vectors[0] if vectors else None
                if query_embedding is not None:
                    embedding_cache.set(_emb_key, query_embedding)
            except Exception as e:
                logger.exception("widget_query: embedding failed project_id=%s: %s", req.project_id, e)
                raise HTTPException(503, detail="AI service temporarily unavailable")

    # ── Retrieve relevant chunks (hybrid: vector + full-text via RRF) ─────────
    chunks: list[str] = []
    sources: list[str] = []
    if query_embedding:
        try:
            chunks, sources = await _retrieve_chunks_hybrid(
                pool,
                req.project_id,
                clean_question,
                query_embedding,
                settings.rag_top_k,
                settings.rag_similarity_threshold,
            )
        except Exception as e:
            logger.exception("widget_query: retrieval failed project_id=%s: %s", req.project_id, e)
            # Don't crash — fall through to no-context path

    # ── Strict mode + no context = use fallback without calling GPT ─────────
    # Only skip GPT when strict_mode is on AND we have no relevant documents AND
    # it's not a conversational exchange (greetings still get a natural reply).
    if cfg.get("strict_mode") and not chunks and not skip_retrieval:
        logger.info("widget_query: strict_mode=True, no chunks → using fallback")
        answer = fallback
    else:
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
        messages = [
            {"role": "system", "content": system_content},
            *history_messages,
            {"role": "user",   "content": clean_question},
        ]
        try:
            resp = await async_openai.chat.completions.create(
                model=settings.chat_model,
                messages=messages,
                max_tokens=max_tokens,
                temperature=0.3,
            )
            answer = (resp.choices[0].message.content or "").strip() or fallback
        except Exception as e:
            logger.exception("widget_query: GPT call failed project_id=%s: %s", req.project_id, e)
            answer = fallback

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    src_json = json.dumps(sources)

    # ── Sync: store messages, get message_id for feedback buttons ─────────────
    msg_id = None
    if session_id:
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO messages (session_id, role, content) VALUES ($1, 'user', $2)",
                    session_id, clean_question,
                )
                row = await conn.fetchrow(
                    "INSERT INTO messages (session_id, role, content, sources, response_time_ms)"
                    " VALUES ($1, 'assistant', $2, $3::jsonb, $4) RETURNING id",
                    session_id, answer, src_json, elapsed_ms,
                )
                await conn.execute("UPDATE chat_sessions SET updated_at = now() WHERE id = $1", session_id)
            msg_id = row["id"] if row else None
        except Exception:
            logger.exception("widget_query: failed to store messages for session %s", session_id)

    # ── Fire-and-forget: analytics logging (max_sim + queries table) ──────────
    async def _log_analytics():
        try:
            max_sim = None
            if query_embedding is not None:
                from pgvector import Vector as _Vec
                q_vec = _Vec(query_embedding)
                async with pool.acquire() as conn:
                    sim_row = await conn.fetchrow(
                        """SELECT max(1 - (c.embedding <=> $2::vector)) AS max_sim
                           FROM chunks c JOIN documents d ON d.id = c.document_id
                           WHERE d.project_id = $1 AND c.embedding IS NOT NULL""",
                        req.project_id, q_vec,
                    )
                max_sim = float(sim_row["max_sim"]) if sim_row and sim_row["max_sim"] is not None else None
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO queries (project_id, question, answer, sources, response_time_ms, session_id, max_similarity)"
                    " VALUES ($1,$2,$3,$4::jsonb,$5,$6,$7)",
                    req.project_id, clean_question, answer, src_json, elapsed_ms, session_id, max_sim,
                )
        except Exception:
            logger.exception("widget_query: failed to log analytics for session %s", session_id)

    asyncio.create_task(_log_analytics())
    out = WidgetQueryOut(answer=answer, session_id=session_id, message_id=msg_id)
    # Cache the answer (exclude session/message IDs — those are per-request)
    query_cache.set(_qcache_key, WidgetQueryOut(answer=answer))
    return out


# ── Streaming widget query ─────────────────────────────────────────────────────

@router.post("/api/widget/query/stream")
async def widget_query_stream(request: Request, req: WidgetQueryIn) -> StreamingResponse:
    """
    Streaming SSE version of /api/widget/query.
    Emits: session_id → token (×N) → message_id → done
    Done event includes low_confidence:true when max_similarity < 0.2.
    """
    ip = _client_ip(request)
    if _widget_rate_limit_exceeded(ip):
        raise HTTPException(429, detail="Rate limit exceeded")

    t0 = time.monotonic()
    settings = get_settings()

    if not settings.openai_api_key:
        raise HTTPException(503, detail="AI service unavailable")

    clean_question = _strip_html(req.question).strip()
    if not clean_question:
        raise HTTPException(400, detail="Question must not be empty after sanitisation")

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")

    # Budget check
    try:
        async with pool.acquire() as conn:
            budget_row = await conn.fetchrow(
                """
                SELECT COALESCE(pl.query_limit, 500) AS query_limit,
                       COALESCE(ut.query_count, 0)   AS query_count
                FROM   projects proj
                LEFT JOIN users u          ON u.id = proj.user_id
                LEFT JOIN subscriptions s  ON s.user_id = u.id AND s.status = 'active'
                LEFT JOIN plans pl         ON pl.id = COALESCE(s.plan_id, 'free')
                LEFT JOIN usage_tracking ut
                       ON ut.user_id = u.id
                      AND ut.month = to_char(now(), 'YYYY-MM')
                WHERE  proj.id = $1
                """,
                req.project_id,
            )
        if budget_row and budget_row["query_count"] >= budget_row["query_limit"]:
            raise HTTPException(402, detail="Query limit reached for this plan")
    except HTTPException:
        raise
    except Exception:
        logger.exception("widget_stream: budget check failed for project %s", req.project_id)

    # Load project config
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
        logger.exception("widget_stream: failed to load project config for %s", req.project_id)

    system_prompt = _build_system_prompt(settings.rag_system_prompt, bot_name, cfg)

    # Session management
    session_id = req.session_id
    if session_id:
        try:
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT id FROM chat_sessions WHERE id = $1 AND project_id = $2",
                    session_id, req.project_id,
                )
            if not row:
                session_id = None
        except Exception:
            session_id = None

    if not session_id:
        try:
            async with pool.acquire() as conn:
                s_row = await conn.fetchrow(
                    "INSERT INTO chat_sessions (project_id, source) VALUES ($1, 'widget') RETURNING id",
                    req.project_id,
                )
            session_id = s_row["id"]
        except Exception:
            logger.exception("widget_stream: failed to create session for project %s", req.project_id)

    # Conversation history
    history_messages: list[dict] = []
    if session_id:
        try:
            async with pool.acquire() as conn:
                hist = await conn.fetch(
                    "SELECT role, content FROM messages WHERE session_id = $1 ORDER BY created_at DESC LIMIT 10",
                    session_id,
                )
            for r in reversed(hist):
                history_messages.append({"role": "user" if r["role"] == "user" else "assistant", "content": r["content"]})
        except Exception:
            pass

    # RAG retrieval
    skip_retrieval = _is_conversational(clean_question)
    query_embedding = None
    if not skip_retrieval:
        try:
            vectors = await get_embeddings_batch([clean_question])
            query_embedding = vectors[0] if vectors else None
        except Exception:
            logger.exception("widget_stream: embedding failed project_id=%s", req.project_id)
            raise HTTPException(503, detail="AI service temporarily unavailable")

    chunks: list[str] = []
    sources: list[str] = []
    if query_embedding:
        query_vec = Vector(query_embedding)
        try:
            async with pool.acquire() as conn:
                rows = await conn.fetch(
                    """SELECT c.text, d.filename, (1 - (c.embedding <=> $2::vector)) AS similarity
                       FROM chunks c
                       JOIN documents d ON d.id = c.document_id
                       WHERE d.project_id = $1 AND c.embedding IS NOT NULL
                       ORDER BY c.embedding <=> $2::vector LIMIT $3""",
                    req.project_id, query_vec, settings.rag_top_k,
                )
            relevant = [r for r in rows if r["similarity"] > settings.rag_similarity_threshold]
            to_use = relevant if relevant else list(rows[:2])
            chunks = [r["text"] for r in to_use]
            sources = list(dict.fromkeys(r["filename"] or "document" for r in to_use))
        except Exception:
            pass

    # Build messages payload
    use_fallback = cfg.get("strict_mode") and not chunks and not skip_retrieval
    if not use_fallback:
        if chunks:
            context_text = "\n\n".join(chunks)
            if len(context_text) > settings.rag_max_context_chars:
                context_text = context_text[:settings.rag_max_context_chars]
            system_content = system_prompt + "\n\nRELEVANT INFORMATION:\n" + context_text
        else:
            system_content = system_prompt
        messages_payload: list[dict] = [
            {"role": "system", "content": system_content},
            *history_messages,
            {"role": "user", "content": clean_question},
        ]
    else:
        messages_payload = []

    async def _gen():
        full_answer = ""
        src_json = json.dumps(sources)

        try:
            if session_id:
                yield f"data: {json.dumps({'type': 'session_id', 'content': str(session_id)})}\n\n"

            if use_fallback:
                full_answer = fallback
                yield f"data: {json.dumps({'type': 'token', 'content': fallback})}\n\n"
            else:
                stream_resp = await async_openai.chat.completions.create(
                    model=settings.chat_model,
                    messages=messages_payload,
                    max_tokens=max_tokens,
                    temperature=0.3,
                    stream=True,
                )
                async for chunk in stream_resp:
                    if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                        token = chunk.choices[0].delta.content
                        full_answer += token
                        yield f"data: {json.dumps({'type': 'token', 'content': token})}\n\n"

                if not full_answer:
                    full_answer = fallback
                    yield f"data: {json.dumps({'type': 'token', 'content': fallback})}\n\n"

        except Exception:
            logger.exception("widget_stream: GPT stream error for project %s", req.project_id)
            yield f"data: {json.dumps({'type': 'error', 'content': 'Something went wrong. Please try again.'})}\n\n"
            return

        elapsed_ms = int((time.monotonic() - t0) * 1000)

        # Store messages
        msg_id = None
        if session_id:
            try:
                async with pool.acquire() as conn:
                    await conn.execute(
                        "INSERT INTO messages (session_id, role, content) VALUES ($1, 'user', $2)",
                        session_id, clean_question,
                    )
                    row = await conn.fetchrow(
                        "INSERT INTO messages (session_id, role, content, sources, response_time_ms)"
                        " VALUES ($1, 'assistant', $2, $3::jsonb, $4) RETURNING id",
                        session_id, full_answer, src_json, elapsed_ms,
                    )
                    await conn.execute(
                        "UPDATE chat_sessions SET updated_at = now() WHERE id = $1", session_id
                    )
                msg_id = row["id"] if row else None
            except Exception:
                logger.exception("widget_stream: failed to store messages for session %s", session_id)

        if msg_id:
            yield f"data: {json.dumps({'type': 'message_id', 'content': str(msg_id)})}\n\n"

        # Compute max_similarity for low_confidence flag
        max_sim_val = None
        if query_embedding is not None:
            try:
                q_vec = Vector(query_embedding)
                async with pool.acquire() as conn:
                    sim_row = await conn.fetchrow(
                        """SELECT max(1 - (c.embedding <=> $2::vector)) AS max_sim
                           FROM chunks c JOIN documents d ON d.id = c.document_id
                           WHERE d.project_id = $1 AND c.embedding IS NOT NULL""",
                        req.project_id, q_vec,
                    )
                max_sim_val = float(sim_row["max_sim"]) if sim_row and sim_row["max_sim"] is not None else None
            except Exception:
                pass

        low_confidence = max_sim_val is not None and max_sim_val < 0.2
        done_payload: dict = {"type": "done", "session_id": str(session_id) if session_id else None}
        if low_confidence:
            done_payload["low_confidence"] = True
        yield f"data: {json.dumps(done_payload)}\n\n"

        # Analytics
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO queries (project_id, question, answer, sources, response_time_ms, session_id, max_similarity)"
                    " VALUES ($1,$2,$3,$4::jsonb,$5,$6,$7)",
                    req.project_id, clean_question, full_answer, src_json, elapsed_ms, session_id, max_sim_val,
                )
        except Exception:
            logger.exception("widget_stream: failed to log analytics for session %s", session_id)

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── Handoff requests ───────────────────────────────────────────────────────────

class HandoffIn(BaseModel):
    project_id: UUID
    session_id: UUID | None = None
    email: str | None = None
    message: str = ""


@router.post("/api/widget/handoff", status_code=200)
async def widget_handoff(req: HandoffIn) -> dict:
    """
    Widget calls this when a user opts into human support (low_confidence flow).
    Inserts a row into handoff_requests; returns confirmation.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")

    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO handoff_requests (project_id, session_id, user_email, user_message)
                   VALUES ($1, $2, $3, $4)""",
                req.project_id,
                req.session_id,
                (req.email or "").strip() or None,
                (req.message or "").strip()[:2000],
            )
    except Exception:
        logger.exception("widget_handoff: failed to insert handoff_request for project %s", req.project_id)
        raise HTTPException(500, detail="Failed to submit handoff request")

    return {"ok": True}
