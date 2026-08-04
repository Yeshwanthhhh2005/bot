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
from typing import Optional
from uuid import UUID

import asyncpg
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI
from pgvector import Vector
from pydantic import BaseModel, Field, model_validator

from server.cache import widget_config_cache
from server.css_sanitizer import sanitize_css as _sanitize_custom_css
from server.config import get_settings
from server.database import get_pool
from server.embedding import get_embeddings_batch
from server.function_tools import execute_tool
from server.custom_tools import get_tools_for_project, execute_custom_action
from server.webhooks import fire_webhooks_for_trigger
from server.middleware.rate_limit import _ip_limiter
from server.usage import (
    check_agentic_call_quota,
    check_feature_access,
    get_plan_for_user,
    get_rag_profile,
    get_rate_limit_for_user,
    increment_query_usage,
    max_tokens_for,
    plan_includes_history,
    plan_includes_multilang,
    MULTILANG_PLAN_IDS,
)

async_openai = AsyncOpenAI()

# ── Customer identity helpers ──────────────────────────────────────────────────

# Maximum allowed token lifetime (seconds). Tokens with exp - iat > this are
# rejected, even if signed correctly. Mitigates the "captured token replayed
# for a week" attack — operators who mint long-lived tokens get an immediate
# validation failure instead of an exploitable window.
_IDENTITY_MAX_LIFETIME_SECONDS = 15 * 60  # 15 minutes
# Allow a small clock skew between issuer (customer's server) and us.
_IDENTITY_CLOCK_SKEW_SECONDS = 60


def _verify_identity_jwt(token: str, secret: str) -> dict | None:
    """Verify an HS256 JWT signed with the project identity_secret. Returns payload or None.

    Validates:
      - algorithm (HS256 only — defeats alg=none and alg=RS256 confusion)
      - HMAC signature
      - exp (required; rejected if past)
      - iat (required; rejected if in the future beyond skew, or older than
        _IDENTITY_MAX_LIFETIME_SECONDS — short-lived tokens only)
      - nbf (optional; rejected if in the future beyond skew)
    """
    import base64
    import hashlib
    import hmac as _hmac
    import time as _time
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        header_b64, payload_b64, sig_b64 = parts

        # 1. Decode header and enforce HS256 to prevent algorithm confusion attacks
        pad = (4 - len(header_b64) % 4) % 4
        header = json.loads(base64.urlsafe_b64decode(header_b64 + "=" * pad))
        if header.get("alg") != "HS256":
            return None

        # 2. Verify HMAC signature
        signing_input = f"{header_b64}.{payload_b64}".encode()
        expected_sig = _hmac.new(secret.encode(), signing_input, hashlib.sha256).digest()
        pad = (4 - len(sig_b64) % 4) % 4
        provided_sig = base64.urlsafe_b64decode(sig_b64 + "=" * pad)
        if not _hmac.compare_digest(expected_sig, provided_sig):
            return None

        # 3. Decode payload
        pad = (4 - len(payload_b64) % 4) % 4
        payload = json.loads(base64.urlsafe_b64decode(payload_b64 + "=" * pad))

        now = _time.time()

        # 4. exp — required, must be in the future
        exp = payload.get("exp")
        if exp is None or not isinstance(exp, (int, float)):
            return None
        if now > float(exp) + _IDENTITY_CLOCK_SKEW_SECONDS:
            return None  # token expired

        # 5. iat — required, used to enforce a short lifetime
        iat = payload.get("iat")
        if iat is None or not isinstance(iat, (int, float)):
            return None
        if float(iat) > now + _IDENTITY_CLOCK_SKEW_SECONDS:
            return None  # iat in the future
        if float(exp) - float(iat) > _IDENTITY_MAX_LIFETIME_SECONDS:
            return None  # lifetime too long — mint a fresh token instead

        # 6. nbf — optional, rejected if in the future
        nbf = payload.get("nbf")
        if nbf is not None and isinstance(nbf, (int, float)):
            if float(nbf) > now + _IDENTITY_CLOCK_SKEW_SECONDS:
                return None

        return payload
    except Exception:
        return None


async def _resolve_customer(pool, project_id: UUID, identity: "UserIdentity") -> UUID | None:
    """Upsert a customer from widget identity. Returns customer UUID or None."""
    email = ((identity.email or "").strip().lower()) or None
    external_id = (identity.external_id or "").strip() or None
    name = (identity.name or "").strip() or None

    if not email and not external_id:
        return None

    try:
        async with pool.acquire() as conn:
            # Look up existing customer by email, then external_id
            row = None
            if email:
                row = await conn.fetchrow(
                    "SELECT id FROM customers WHERE project_id=$1 AND email=$2",
                    project_id, email,
                )
            if not row and external_id:
                row = await conn.fetchrow(
                    "SELECT id FROM customers WHERE project_id=$1 AND external_id=$2",
                    project_id, external_id,
                )

            if row:
                customer_id = row["id"]
                await conn.execute(
                    """UPDATE customers SET last_seen_at=now(),
                       email=COALESCE($2, email),
                       external_id=COALESCE($3, external_id),
                       name=COALESCE($4, name)
                       WHERE id=$1""",
                    customer_id, email, external_id, name,
                )
            else:
                new_row = await conn.fetchrow(
                    """INSERT INTO customers (project_id, external_id, email, name)
                       VALUES ($1, $2, $3, $4) RETURNING id""",
                    project_id, external_id, email, name,
                )
                customer_id = new_row["id"]
        return customer_id
    except Exception as exc:
        logger.warning("_resolve_customer: failed project=%s: %s", project_id, exc)
        return None


# ── Embed activation: in-memory set of project IDs confirmed active externally ─
_activated_projects: set[str] = set()

def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return (request.client.host if request.client else None) or "unknown"


def _strip_html(text: str) -> str:
    """Remove HTML tags from text to prevent prompt injection / XSS."""
    return re.sub(r"<[^>]+>", "", text)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["widget"])

# ── Language map (code → display name) ────────────────────────────────────────
# Per-project throttle for the pii.detected audit row. Resets on server
# restart; for multi-worker deployments use Redis if you want a distributed
# limit. The cap is "noisy enough to investigate, not floody."
_PII_AUDIT_INTERVAL_SEC = 60
_pii_audit_last: dict[str, float] = {}

# Per-session concurrency guard: prevents two simultaneous agentic turns on the
# same session (which would double-bill, race on message inserts, etc.).
# asyncio is single-threaded so a plain set is safe without additional locking.
_active_sessions: set[str] = set()


def _origin_allowed(host: str, allowed: list[str]) -> bool:
    """Match host (e.g. ``app.acme.com:443``) against an allowlist entry.

    Each allowlist entry is a bare host or host:port. Entries match the host
    exactly OR as a subdomain (``acme.com`` matches ``app.acme.com``). Ports
    must match exactly when present in either side.
    """
    if not host:
        return False
    h = host.lower()
    for entry in allowed:
        e = (entry or "").strip().lower()
        if not e:
            continue
        if h == e:
            return True
        # Subdomain match: ``acme.com`` accepts ``app.acme.com`` but not
        # ``evilacme.com``. Port must match if entry specifies one.
        if "/" not in e and ":" not in e and h.endswith("." + e):
            return True
    return False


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
# Compact one-liners (was 3–4 line paragraphs). Sound + filler-skipping rules
# are already implied by the base prompt; no need to repeat them per tone.
_PERSONALITY_TONES: dict[str, str] = {
    "friendly":   "Tone: warm and conversational, like a helpful colleague.",
    "formal":     "Tone: professional and precise; complete sentences, no slang.",
    "concise":    "Tone: direct and brief; no preamble, no filler.",
    "supportive": "Tone: warm and reassuring; acknowledge before answering.",
    "neutral":    "Tone: balanced and factual; lead with facts.",
}

def _get_temperature(cfg: dict) -> float:
    """Derive OpenAI temperature from behavior config.

    Factual fidelity comes from authoritative RAG context, not from low temperature,
    so we can run hot enough for natural-sounding language. Strict mode is the one
    case where deterministic output matters (the user has explicitly opted into
    "no extrapolation").
    """
    if cfg.get("strict_mode"):
        return 0.0
    base = {"friendly": 0.6, "formal": 0.3, "concise": 0.3, "supportive": 0.6, "neutral": 0.4}.get(
        cfg.get("personality", "friendly"), 0.5
    )
    return round(min(base + (0.1 if cfg.get("use_emojis") else 0.0), 0.7), 2)

# ── Response length → max_tokens ──────────────────────────────────────────────
# Bumped so exhaustive "list all" queries can return comprehensive answers without
# being chopped mid-list. gpt-4o-mini supports 16K output tokens so these are safe.
_LENGTH_TOKENS: dict[str, int] = {"short": 500, "medium": 1500, "detailed": 4096}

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
            # Bound the in-memory cache (keyed by message+lang) so a project that
            # frequently edits its welcome message can't grow it without limit.
            if len(_welcome_translation_cache) >= 1000:
                _welcome_translation_cache.clear()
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
    # New customization fields — see Customization page "Message Colors" section
    input_bg_color: str = ""
    ui_accent_color: str = ""
    allow_streaming: bool = False
    show_powered_by: bool = True
    themes_available: str = "limited"
    custom_css: str = ""
    language: str = "en"
    starter_questions: list[str] = Field(default_factory=list)
    # "online" when the project owner still has query balance, "offline" when
    # they've burned through it. Widget reads this on init and recomputes it
    # from server-pushed events while a chat is in progress. Computed live
    # (post-cache) so it stays accurate without invalidating widget_config_cache.
    bot_status: str = "online"
    # True only when ALL of: (a) the owner's plan allows handoff, (b) the
    # operator toggled handoff_enabled ON, (c) at least one trigger is set.
    # Widget MUST refuse to show the "Talk to a human?" prompt when this is
    # False — otherwise free-trial users see the prompt on every low-confidence
    # turn, click Yes, and hit a 402 from /api/widget/handoff. Single source
    # of truth so the UI and the submit endpoint stay in lock-step.
    handoff_available: bool = False
    # Voice agent (read-aloud tier): whether the operator enabled spoken
    # answers, and which voice to synthesize with. When False the widget must
    # not render a speaker control — /api/widget/tts would 403 anyway.
    voice_enabled: bool = False
    voice: str = "alloy"


async def _compute_bot_status(project_id: UUID) -> str:
    """Resolve the project owner's live quota into an 'online'/'offline' flag.

    Pure read, no side-effects; safe to call from cached and uncached
    branches of the widget config endpoint. Fail-open ('online') on any
    DB error so a transient blip doesn't take the widget offline.
    """
    try:
        from server.usage import is_quota_exhausted
        pool = await get_pool()
        async with pool.acquire() as conn:
            owner = await conn.fetchrow(
                "SELECT user_id FROM projects WHERE id = $1", project_id,
            )
        if not owner or not owner["user_id"]:
            return "online"
        exhausted = await is_quota_exhausted(pool, owner["user_id"])
        return "offline" if exhausted else "online"
    except Exception:
        logger.exception("_compute_bot_status: failed for %s", project_id)
        return "online"


def _is_external_embed_request(request: Request) -> bool:
    """True when the request is a REAL widget load on a public page (a customer
    site OR our own landing page), as opposed to the in-dashboard preview.

    The dashboard preview is identified by an explicit ``X-BotPlexus-Test``
    header (sent by InlineChatPreview), which is the ONLY reliable signal —
    earlier host-based heuristics were fragile behind the Cloudflare proxy and,
    worse, excluded our own ``botplexus.com`` host, so the demo widget genuinely
    live on the landing page read as "Not active". Now anything that isn't the
    preview and isn't a localhost/dev origin counts as a real embed.
    """
    check = request.headers.get("origin") or request.headers.get("referer") or ""
    if not check:
        return False
    # In-dashboard preview / owner test → never a real public embed.
    if (
        request.headers.get("X-BotPlexus-Test") == "1"
        or request.headers.get("X-BotBlend-Test") == "1"
        or request.headers.get("X-BotGPT-Test") == "1"
    ):
        return False
    from urllib.parse import urlparse as _urlparse

    host = (_urlparse(check).hostname or "").lower()
    if not host:
        return False
    # Dev/local origins never count as "live on the web".
    if host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"}:
        return False
    return True


@router.get("/api/widget/config", response_model=WidgetConfigPublic)
async def get_widget_config_public(
    request: Request,
    project_id: UUID = Query(..., description="Project ID for the embedded widget"),
) -> WidgetConfigPublic:
    """
    Public widget appearance config. Used by widget.js on page load.
    CORS allowed for any origin.
    """
    cache_key = str(project_id)

    # ── Detect external embed and mark project activated ───────────────────────
    # Real external embed only (dashboard preview / self-embed excluded). See
    # _is_external_embed_request for the Cloudflare-proxy-safe host check.
    if _is_external_embed_request(request) and cache_key not in _activated_projects:
        _activated_projects.add(cache_key)
        try:
            _pool = await get_pool()
            async with _pool.acquire() as _conn:
                _cfg_row = await _conn.fetchrow(
                    "SELECT widget_config FROM projects WHERE id = $1", project_id
                )
                if _cfg_row:
                    _raw = _cfg_row["widget_config"]
                    _existing = json.loads(_raw) if isinstance(_raw, str) else (_raw or {})
                    if not _existing.get("embed_activated"):
                        await _conn.execute(
                            "UPDATE projects SET widget_config = "
                            "COALESCE(widget_config, '{}')::jsonb || $2::jsonb WHERE id = $1",
                            project_id,
                            json.dumps({"embed_activated": True}),
                        )
                        widget_config_cache.delete(cache_key)
        except Exception:
            logger.exception("get_widget_config_public: activation failed for %s", project_id)
            _activated_projects.discard(cache_key)
    # ──────────────────────────────────────────────────────────────────────────

    cached = widget_config_cache.get(cache_key)
    if cached is not None:
        # bot_status is intentionally NOT cached — recompute it from live
        # subscription balance so the widget switches to "Offline" the moment
        # the operator's quota hits zero, with no cache-bust required.
        cached_status = await _compute_bot_status(project_id)
        if cached.bot_status != cached_status:
            cached = cached.model_copy(update={"bot_status": cached_status})
        return cached

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT widget_config, chatbot_config, voice_config,"
            "       handoff_enabled, handoff_triggers"
            "  FROM projects WHERE id = $1",
            project_id,
        )
    if not row:
        raise HTTPException(404, detail="Project not found")
    raw = row["widget_config"]
    cfg = json.loads(raw) if isinstance(raw, str) else (raw or {})

    raw_cc = row["chatbot_config"]
    cc = json.loads(raw_cc) if isinstance(raw_cc, str) else (raw_cc or {})
    lang = (cc.get("language") or "en").strip() or "en"

    # Voice config (JSONB). Only surfaced to the widget when the operator has
    # both enabled voice AND chosen to embed it in the chat widget.
    raw_vc = row["voice_config"]
    vc = json.loads(raw_vc) if isinstance(raw_vc, str) else (raw_vc or {})
    _voice_enabled = bool(vc.get("enabled", False)) and bool(vc.get("embed_in_widget", True))
    _voice = (vc.get("voice") or "alloy").strip() or "alloy"

    # Toggle + triggers, normalised for the handoff_available computation below.
    # The triggers column is JSONB; asyncpg may hand back either a list or the
    # raw JSON string depending on driver version.
    _ho_enabled = bool(row["handoff_enabled"])
    _ho_raw = row["handoff_triggers"]
    if isinstance(_ho_raw, str):
        try:
            _ho_raw = json.loads(_ho_raw)
        except json.JSONDecodeError:
            _ho_raw = []
    _ho_has_triggers = bool([t for t in (_ho_raw or []) if str(t).strip()])

    welcome_raw = cfg.get("welcome_message", "Hi! How can I help you today?")
    welcome_message = await _translate_welcome(welcome_raw, lang)

    # Look up the project owner's plan for feature gating.
    #
    # BUGFIX: this endpoint previously read the raw plan flags even when
    # MOCK_BILLING=true was set. The dashboard's /api/billing/usage already
    # honors the bypass and tells the dashboard "themes=all", so users on
    # the free plan could pick + save Rose/Forest/Neon and see them render
    # in the Customization preview. Then widget.js would call this endpoint,
    # receive themes_available='limited', silently downgrade to 'default',
    # and render a plain white panel — the dashboard preview and the live
    # widget disagreed. Honor MOCK_BILLING here too so dev/test parity holds.
    import os as _os
    _mock_billing = _os.getenv("MOCK_BILLING", "false").lower() in ("1", "true", "yes")
    allow_streaming = False
    show_powered_by = True
    themes_available = "limited"
    allow_custom_css = False
    _plan_allows_multilang = False
    # Default to plan disallowing handoff. We then override below if either
    # MOCK_BILLING is on or the owner's actual plan has allow_handoff=True.
    # Fail-closed: any error path leaves handoff disabled.
    _plan_allows_handoff = False
    if _mock_billing:
        allow_streaming = True
        show_powered_by = False
        themes_available = "all"
        allow_custom_css = True
        _plan_allows_handoff = True
        _plan_allows_multilang = True
    else:
        try:
            async with pool.acquire() as conn:
                owner_row = await conn.fetchrow(
                    "SELECT user_id FROM projects WHERE id = $1", project_id
                )
            if owner_row and owner_row["user_id"]:
                plan = await get_plan_for_user(pool, owner_row["user_id"])
                allow_streaming = bool(plan.get("allow_streaming", False))
                show_powered_by = not bool(plan.get("allow_remove_branding", False))
                themes_available = plan.get("themes_available", "limited")
                allow_custom_css = bool(plan.get("allow_custom_css", False))
                _plan_allows_handoff = bool(plan.get("allow_handoff", False))
                _plan_allows_multilang = (plan.get("id") or "free").lower() in MULTILANG_PLAN_IDS
        except Exception:
            logger.exception("get_widget_config_public: failed to load plan for project %s", project_id)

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
        input_bg_color=cfg.get("input_bg_color", ""),
        ui_accent_color=cfg.get("ui_accent_color", ""),
        allow_streaming=allow_streaming,
        show_powered_by=show_powered_by,
        themes_available=themes_available,
        custom_css=_sanitize_custom_css(cfg.get("custom_css", "")) if allow_custom_css else "",
        language=(cc.get("language", "en") or "en") if _plan_allows_multilang else "en",
        # starter_questions now stored as ``[{question, answer?}]`` server-side
        # but exposed to the widget bundle as a plain ``list[str]`` so legacy
        # clients keep working. Answer-lookup happens in pipeline.py when the
        # widget POSTs the chosen question back.
        starter_questions=[
            (entry["question"] if isinstance(entry, dict) else entry)
            for entry in (cc.get("starter_questions", []) or [])
            if (isinstance(entry, dict) and entry.get("question")) or (isinstance(entry, str) and entry.strip())
        ],
        bot_status="online",  # placeholder; overlaid below
        # Three independent ANDs: plan-allows + operator-enabled + has-triggers.
        # Any one false → widget refuses to show the "Talk to a human?" prompt.
        handoff_available=bool(
            _plan_allows_handoff and _ho_enabled and _ho_has_triggers
        ),
        voice_enabled=_voice_enabled,
        voice=_voice,
    )
    widget_config_cache.set(cache_key, result)
    # Compute live status AFTER cache write so cached responses stay light
    # (no quota lookup baked into the cached payload).
    result = result.model_copy(update={"bot_status": await _compute_bot_status(project_id)})
    return result


# ── Public widget query ────────────────────────────────────────────────────────

class WidgetQueryIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    project_id: UUID
    session_id: UUID | None = None  # B3: optional session for multi-turn history
    voice: bool = False             # answer will be spoken (voice call)


class WidgetQueryOut(BaseModel):
    answer: str
    sources: list[str] = Field(default_factory=list, exclude=True)
    session_id: UUID | None = None      # B3: returned session ID
    message_id: UUID | None = None      # for feedback buttons in widget.js
    low_confidence: bool = False        # True when max RAG similarity < 0.2
    suggested_topics: list[str] = Field(default_factory=list)   # from suggest_related_topics tool
    action_taken: str | None = None     # "escalated" | "lead_captured" when a tool fired
    # Bug 1 fix: when the project owner's query balance is exhausted we
    # return the static QUOTA_EXHAUSTED_MESSAGE here (no LLM call) and set
    # this flag so the widget flips its indicator + locks the input.
    quota_exhausted: bool = False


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
    # Typo-tolerant greetings — catches "helo", "helllo", "hii", "hiiii",
    # "heyy", "heeyyy" etc. that wouldn't survive an exact-match check and
    # otherwise get routed into RAG (where they match nothing and trigger
    # the "I don't have info" fallback). Each base is a regex of the form
    # "h+e+l+l*o+|h+i+|h+e+y+|hola+|yo+" so doubled / typo'd letters all
    # collapse to the same greeting. Single-token only — anything with a
    # space goes through normal exact-matching above so we don't swallow
    # real questions like "hi how does your product work".
    if " " not in q:
        import re as _re
        if _re.fullmatch(r"h+e+l+l*o+|h+i+|h+e+y+|hola+|yo+|sup+", q):
            return True
    return False


_IDENTIFIER_REGEX = r'\b([A-Za-z]{2,10})[\s\-]?(\d{1,3})\b'

# Common English words that look like a prefix to the identifier regex. Without
# this filter, the question "NPT-001, 002, 003 and 004" produces "and-004" as
# a fake identifier (because "and" + "004" matches the regex). Anything in this
# set gets dropped when paired with bare digits.
#
# Also covers range / quantity prepositions ("from 1 to 20", "between 5 and 10",
# "first 10", "top 5") so those bare digits get treated as range bounds in the
# range-expansion pass below, not as fake-prefix identifiers.
_IDENTIFIER_STOPWORD_PREFIXES: frozenset[str] = frozenset({
    "and", "or", "the", "of", "in", "on", "at", "to", "is", "it", "as",
    "by", "for", "but", "if", "no", "be", "do", "an", "we", "us",
    "you", "my", "me", "go", "so", "up",
    # Range / position / quantity words — these can sit next to a digit but
    # never form a real identifier.
    "from", "through", "thru", "till", "until", "upto", "between",
    "first", "last", "next", "top", "bottom", "all", "every", "each",
    "give", "tell", "show", "list", "explain", "describe", "summarize",
    "any", "some", "many", "few", "one", "two", "ten", "hundred",
    "about", "regarding", "concerning",
})

# Range patterns: 'X to Y', 'X through Y', 'X-Y', 'X..Y'. Matches when both
# sides are 1–3 digit numbers. Used by _extract_identifier_fts_query to
# enumerate range expressions like 'NPT 1 to 20' into 20 explicit identifiers.
_RANGE_REGEX = r'(?:from\s+)?(\d{1,3})\s*(?:to|through|thru|till|until|-|\.\.|–|—)\s*(\d{1,3})\b'

# Hard cap on range expansion. Stops "list NPTs 1 to 9999" from generating
# 9999 FTS queries. 30 covers any realistic "give me an overview of all the
# stories" ask without melting the DB pool.
_MAX_RANGE_EXPANSION = 30


def _extract_identifier_fts_query(question: str) -> str | None:
    """
    Extract identifier tokens from the question and return them in zero-padded
    hyphenated form for FTS fallback matching.

    Postgres tokenizes 'NPT-019' as ('npt', '-019') — with the leading hyphen.
    A raw query for 'NPT 19' becomes 'npt' & '19', which never matches '-019'.

    By extracting just the identifier portion and rewriting it to 'NPT-019',
    the FTS query becomes 'npt' & '-019', which does match.

    Returning only the identifiers (not the full question) avoids AND-requiring
    non-stop-words like 'tell', 'about', 'explain' that won't be in the chunk.

    Shorthand handling: once the question establishes a prefix ("NPT-001, 002,
    003"), subsequent bare digits are treated as the same family. This catches
    the common "tell me about NPT 1, 2, and 3" pattern that otherwise only
    surfaces the first identifier's chunk.

    Returns None when no identifiers are found (caller skips the fallback).
    """
    import re

    # First pass: explicit prefix+digit matches. Drop English-word prefixes
    # (and/the/is/…) that would otherwise produce junk like "and-004".
    raw_matches = re.findall(_IDENTIFIER_REGEX, question, re.IGNORECASE)
    real_matches: list[tuple[str, str]] = [
        (prefix, digits)
        for prefix, digits in raw_matches
        if prefix.lower() not in _IDENTIFIER_STOPWORD_PREFIXES
    ]

    # Range pass — extract patterns like "1 to 20", "from 5 through 10",
    # "NPT 3-7". We don't need a real_matches anchor here: a digit range
    # alone ("the NPTs from 1 to 20") is a strong enough signal even
    # without an explicit prefix in the question, *provided* the question
    # has some prefix anchor we can use. If the question has no prefix at
    # all but does have a range, the dominant prefix will fall back below.
    range_spans: list[tuple[int, int]] = []  # spans consumed by ranges
    range_pairs: list[tuple[int, int]] = []  # (start_digit, end_digit)
    for m in re.finditer(_RANGE_REGEX, question, re.IGNORECASE):
        try:
            a, b = int(m.group(1)), int(m.group(2))
        except ValueError:
            continue
        if a > b:
            a, b = b, a
        if b - a > _MAX_RANGE_EXPANSION:
            # Cap to avoid pathological expansion.
            b = a + _MAX_RANGE_EXPANSION
        range_pairs.append((a, b))
        range_spans.append(m.span())

    if not real_matches and not range_pairs:
        return None

    # Establish the dominant prefix.
    #
    # Source A: most-frequent prefix from real_matches.
    # Source B (fallback for range-only questions like "the NPTs from 1 to 20"):
    #   scan for uppercase-looking abbreviations in the question. Strip a
    #   trailing lowercase 's' so "NPTs" -> "NPT". This is what lets us
    #   answer broad asks where the user never writes a full identifier.
    from collections import Counter
    if real_matches:
        prefix_counts: Counter[str] = Counter(p.upper() for p, _ in real_matches)
        dominant_prefix = prefix_counts.most_common(1)[0][0]
    else:
        # All-caps word 2–6 letters, optionally followed by lowercase 's' for
        # plural ('NPTs'). The plural 's' is dropped from the prefix.
        upper_matches = re.findall(r'\b([A-Z]{2,6})s?\b', question)
        # Filter out common upper-case English ('AM','PM','OK','YES','NO'…).
        upper_matches = [
            u for u in upper_matches
            if u.lower() not in _IDENTIFIER_STOPWORD_PREFIXES
            and u not in {"AM", "PM", "OK", "YES", "NO", "USA", "UK"}
        ]
        if not upper_matches:
            return None
        prefix_counts: Counter[str] = Counter(upper_matches)
        dominant_prefix = prefix_counts.most_common(1)[0][0]

    # Expand ranges to explicit identifiers.
    expanded: list[tuple[str, str]] = list(real_matches)
    for a, b in range_pairs:
        for n in range(a, b + 1):
            expanded.append((dominant_prefix, str(n)))

    # Second pass: bare-digit shorthand. Find every standalone 1–3 digit
    # number that ISN'T already part of a real prefix+digit match OR
    # inside a range expression, and pair it with the dominant prefix.
    # Avoids double-counting by tracking the digit spans we've already
    # consumed.
    consumed_digit_spans: set[tuple[int, int]] = set()
    for m in re.finditer(_IDENTIFIER_REGEX, question, re.IGNORECASE):
        if m.group(1).lower() in _IDENTIFIER_STOPWORD_PREFIXES:
            continue
        consumed_digit_spans.add(m.span(2))  # digit-group span

    def _in_range_span(pos: tuple[int, int]) -> bool:
        return any(rs <= pos[0] and pos[1] <= re_ for rs, re_ in range_spans)

    for m in re.finditer(r'\b(\d{1,3})\b', question):
        if m.span() in consumed_digit_spans or _in_range_span(m.span()):
            continue
        expanded.append((dominant_prefix, m.group(1)))

    # Dedupe while preserving order (first occurrence wins).
    seen: set[tuple[str, str]] = set()
    unique: list[tuple[str, str]] = []
    for p, d in expanded:
        key = (p.upper(), d.lstrip("0") or "0")
        if key not in seen:
            seen.add(key)
            unique.append((p, d))

    return " ".join(f"{p.upper()}-{d.zfill(3)}" for p, d in unique)


def _normalize_identifiers_in_text(text: str, context_text_lower: str) -> tuple[str, list[str]]:
    """Rewrite loose identifier forms ('NPT 4', 'NPT-4') in *text* to the
    canonical zero-padded hyphenated form ('NPT-004') — but ONLY when the
    canonical form actually appears in *context_text_lower*. This is the
    final-mile fix for the LLM literal-string-match problem: even with the
    alias hint, gpt-4o-mini intermittently refuses to bridge 'NPT 4' (in the
    question) and 'NPT-004' (in the docs). Rewriting the question itself
    removes the ambiguity entirely — the LLM only ever sees the canonical
    form that matches the doc.

    Two-pass handling:
      Pass 1: explicit ``prefix+digits`` matches ('NPT 4' → 'NPT-004').
              Stopword prefixes ('and', 'the', …) are skipped so we don't
              produce junk like 'and-004' from "NPT-001 and 004".
      Pass 2: shorthand bare digits — once Pass 1 has established a dominant
              prefix, *standalone* 1–3 digit numbers ('002' in "NPT-001, 002")
              get the prefix applied. Only fires if Pass 1 found at least one
              real identifier; otherwise plain numbers ('page 5', 'in 2024')
              would be wrongly identified as IDs.

    Returns (rewritten_text, list_of_substitutions_made). Empty list means
    no substitutions happened. Pure-Python, no LLM.

    The grounding gate (canonical form must be in context) prevents us from
    inventing aliases the docs don't contain — e.g., a question 'tell me
    about ABC 99' wouldn't get rewritten to 'ABC-099' if no chunk mentions
    'ABC-099'. Saves us from confidently misleading the LLM.
    """
    import re
    from collections import Counter

    substitutions: list[str] = []
    consumed_spans: set[tuple[int, int]] = set()

    # ── Pass 1: prefix+digits ────────────────────────────────────────────
    def _sub_real(m: "re.Match[str]") -> str:
        prefix = m.group(1)
        digits = m.group(2)
        if prefix.lower() in _IDENTIFIER_STOPWORD_PREFIXES:
            # English word + number — not a real identifier.
            return m.group(0)
        canonical = f"{prefix.upper()}-{digits.zfill(3)}"
        if canonical.lower() not in context_text_lower:
            # Doc doesn't contain this identifier — leave the user's text
            # alone so we don't invent an alias.
            return m.group(0)
        consumed_spans.add(m.span(2))
        substitutions.append(f"{m.group(0).strip()} -> {canonical}")
        return canonical

    rewritten = re.sub(_IDENTIFIER_REGEX, _sub_real, text, flags=re.IGNORECASE)

    # ── Pass 2: shorthand bare digits ────────────────────────────────────
    # Need to know the dominant prefix from successful Pass-1 substitutions.
    if substitutions:
        prefix_hits = [s.split(" -> ", 1)[1].split("-", 1)[0] for s in substitutions]
        dominant_prefix = Counter(prefix_hits).most_common(1)[0][0]

        # Re-scan the ORIGINAL text (not the rewritten one) for bare digits.
        # consumed_spans are spans from the *original* text; using them
        # against the original is correct. We then translate to the
        # rewritten text by length-difference tracking is too brittle —
        # easier: do this pass over the original, then re-run pass 1's
        # substitution map on the result.
        def _sub_bare(m: "re.Match[str]") -> str:
            if m.span() in consumed_spans:
                return m.group(0)
            digits = m.group(1)
            canonical = f"{dominant_prefix}-{digits.zfill(3)}"
            if canonical.lower() not in context_text_lower:
                return m.group(0)
            substitutions.append(f"{m.group(0).strip()} (shorthand) -> {canonical}")
            return canonical

        # Run shorthand expansion on the ORIGINAL text using the
        # already-collected consumed_spans, then merge with Pass 1's edits
        # by re-running Pass 1 on the result. Cheap and correct.
        intermediate = re.sub(r"\b(\d{1,3})\b", _sub_bare, text)
        # Re-apply Pass 1 (idempotent for already-canonical forms; no-op
        # for genuine prefix+digit hits since they were already replaced).
        rewritten = re.sub(_IDENTIFIER_REGEX, _sub_real, intermediate, flags=re.IGNORECASE)

    return rewritten, substitutions


# Stopwords to ignore when computing token overlap between question + chunks.
# Keeping this short so the rerank stays O(N) and adds <1ms latency per query.
_RERANK_STOPWORDS: frozenset[str] = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "do", "does", "did",
    "for", "from", "had", "has", "have", "i", "if", "in", "is", "it", "its",
    "me", "my", "of", "on", "or", "our", "the", "to", "we", "what", "when",
    "where", "which", "who", "why", "with", "you", "your", "this", "that",
    "these", "those", "how", "can", "could", "would", "should", "will",
    "about", "into", "out", "up", "down", "us", "they", "them", "their",
})

_RERANK_TOP_N = 6   # post-rerank ceiling. Was 3, but the answer was often in
                    # chunk #4-6 — at top_n=3 the LLM never saw it and replied
                    # "not specified". 6 lets the answer survive even when the
                    # ranker mis-orders. max_context_chars truncates downstream
                    # so the extra chunks cost a couple hundred tokens at most.
_RERANK_MIN_N = 2   # always keep at least this many to avoid starving the LLM

# ── 3-tier RAG response thresholds ────────────────────────────────────────────
# Drive the trade-off between LLM cost and answer quality based on how
# confident the retriever is. See `widget_query_stream` for the dispatch.
#
# Thresholds are calibrated for text-embedding-3-small (1536d cosine), not the
# generic ≥ 0.90 numbers you see in cross-encoder / OpenAI-Ada-002 guides:
# this model's similarity for paraphrase-of-the-target-chunk lands in
# 0.45–0.70, not 0.85–1.0. We confirmed by measuring real NPT queries.
# Tier 1 used to fire at 0.60 — way too eager. It was shipping mid-sentence
# raw chunks (with markdown artifacts, headings inlined, etc.) for moderate
# matches like "what is X?" against an FAQ chunk. The user-visible result was
# answers that looked copy-pasted from a doc, because they were. Lifted to
# 0.92 so the verbatim path only fires when the top chunk is essentially a
# perfect paraphrase — everything else flows through Tier 2 / Tier 3 where
# the LLM synthesizes.
TIER1_SIMILARITY_FLOOR = 0.92   # ≥ this: return the top chunk verbatim, zero LLM tokens.
TIER2_SIMILARITY_FLOOR = 0.40   # ≥ this: cheap LLM + lean prompt + tight max_tokens.

# Tier 1 validation thresholds — a high similarity score is necessary but
# not sufficient to ship a chunk verbatim. These guard against very-short
# or low-overlap chunks that "match" semantically but don't actually
# answer the user's question.
TIER1_MIN_CHUNK_LENGTH_CHARS = 200       # too-short chunks demote to Tier 2
TIER1_MIN_QUESTION_OVERLAP   = 0.20      # token overlap floor: question vs chunk
TIER2_MODEL = "gpt-4o-mini"     # Cheap synthesis model.
TIER2_MAX_TOKENS = 300          # Tight cap — factual lookups don't need essays.
# Rewritten to force natural synthesis. The old prompt said "Only say the
# answer isn't available if the context contains absolutely nothing" —
# which the model dutifully paraphrased as the exact stilted phrase "The
# answer isn't available." Real customers got that on a typo'd greeting.
# This version never invokes "context" or "available" as the failure mode.
TIER2_SYSTEM_PROMPT = (
    "You are the company's assistant. Answer the user's question by "
    "REWRITING information from the knowledge provided in the user's "
    "message into your own clean sentences — never paste raw paragraphs, "
    "headings, bullet lists, or markdown artifacts. If the answer is "
    "phrased differently than the question, or split across sections, "
    "stitch the right pieces together. Use partial matches when they help.\n"
    "\n"
    "Never use these phrases (or close paraphrases): 'the context', "
    "'the provided context', 'the provided information', 'the available "
    "information', 'the documents', 'the knowledge base', 'based on the "
    "context', 'the context does not provide', 'the answer isn't available', "
    "'information is not available'. When you genuinely cannot answer, say "
    "it like a real person: \"I don't have info on that — want me to point "
    "you to support?\"\n"
    "\n"
    "Be concise, accurate, and conversational. Two to four sentences for "
    "most questions."
)


def _handoff_rule_block(triggers: list[str]) -> str:
    """The HANDOFF system-prompt block. Built once and reused by both
    Tier 2 (cheap synth) and Tier 3 (full prompt) so the wording stays
    consistent. The block is placed at the TOP of the system prompt so
    the model evaluates it before its synthesis instinct kicks in.
    Returns empty string when there are no triggers.
    """
    cleaned = [_safe_for_prompt(t, limit=200) for t in (triggers or [])[:20]]
    bullets = "\n".join(f"- {t}" for t in cleaned if t)
    if not bullets:
        return ""
    return (
        # Imperative, all-caps, single-sentence rule with an explicit
        # don't-answer clause. Small models (gpt-4o-mini, Llama 3) ignore
        # a polite "MUST begin with" when retrieval handed them a clear
        # answer to give — they default to helpfulness. The
        # "DO NOT answer / DO NOT explain" lines are needed to override
        # that instinct, and putting the rule FIRST in the prompt gives
        # it priority over synthesis rules that follow.
        "===== HANDOFF CHECK (RUN THIS FIRST, BEFORE EVERYTHING ELSE) =====\n"
        "Compare the user's latest message to the trigger conditions "
        "below. If the user's intent matches ANY trigger — even loosely, "
        "even if you know the answer, even if context contains the "
        "information — STOP. Your ENTIRE reply must be only:\n"
        f"{HANDOFF_SENTINEL}\n"
        "Nothing else. No explanation. No greeting. No answer. No "
        "apology. Just the sentinel. The system will replace it with "
        "the operator's escalation message — your job is solely to "
        "detect the match and emit the sentinel.\n"
        "\n"
        "<handoff_triggers>\n"
        f"{bullets}\n"
        "</handoff_triggers>\n"
        "\n"
        "EXAMPLES (so the rule is unambiguous):\n"
        "- User: 'how do I get a refund?'  → if 'refund' is a trigger, "
        f"reply: {HANDOFF_SENTINEL}\n"
        "- User: 'what's your refund policy?'  → still matches, reply: "
        f"{HANDOFF_SENTINEL}\n"
        "- User: 'i want my money back'  → semantically matches a "
        f"refund trigger, reply: {HANDOFF_SENTINEL}\n"
        "- User: 'do you take returns?'  → if 'refund' is a trigger, "
        f"reply: {HANDOFF_SENTINEL}\n"
        "===== END HANDOFF CHECK =====\n"
    )


def _tier2_prompt_with_handoff(triggers: list[str]) -> str:
    """Return Tier 2 system prompt with the HANDOFF rule PREPENDED (not
    appended). Tier 2 normally uses the lean prompt, which strips out
    the operator's escalation rules — so well-matched RAG queries like
    "I want a refund" silently bypass operator-configured handoff. This
    helper preserves the Tier 2 cost optimisation while letting the LLM
    emit the [[HANDOFF]] sentinel when a trigger matches.
    """
    rule = _handoff_rule_block(triggers)
    if not rule:
        return TIER2_SYSTEM_PROMPT
    # Rule FIRST so the model evaluates it before synthesis rules below.
    return rule + "\n" + TIER2_SYSTEM_PROMPT


# Common PDF text-extraction artifacts. PyMuPDF emits these for bullets and
# decorative glyphs; if we hand them straight back to the user (Tier 1 path)
# they look like garbage. Stripped to ASCII bullets so the formatting still
# reads.
_PDF_BULLET_RE = re.compile(r"[-●▪■•]")
_REPLACEMENT_CHAR_RE = re.compile(r"�")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


def _clean_chunk_for_direct_return(text: str) -> str:
    """Light cleanup pass for Tier 1 (zero-LLM) direct chunk returns.

    Strips PDF private-use-area glyphs, replacement chars (encoding fallout),
    and collapses runs of blank lines. Does NOT rewrite punctuation or
    sentences — Tier 1 only fires on a ≥ 0.90 similarity hit where the
    chunk text already answers the question.
    """
    if not text:
        return ""
    cleaned = _PDF_BULLET_RE.sub("- ", text)
    cleaned = _REPLACEMENT_CHAR_RE.sub("'", cleaned)
    cleaned = _MULTI_NEWLINE_RE.sub("\n\n", cleaned)
    return cleaned.strip()


def _rerank_chunks(question: str, candidates: list[tuple[str, str, float]]) -> list[tuple[str, str, float]]:
    """Cheap keyword-overlap re-ranker with identifier boost.

    Boosts chunks whose tokens overlap the question's content words. Avoids
    a second LLM call (a cross-encoder rerank like cohere/rerank-3 costs
    ~$1/1k queries and adds latency) while still cutting the typical chunk
    count from 6–12 → 3–6 — which is what the generator actually uses.

    Input/output: list of (text, source, similarity). Sort key blends three
    signals (in priority order):

      1. **identifier-presence bonus** — when the question contains a
         normalised identifier like NPT-004, chunks containing that exact
         token get a large additive bonus. This is the dominant signal for
         "what is NPT 4" / "tell me about ticket #42" style queries where
         the same prefix ('npt', '#') appears in many candidate chunks and
         only the trailing identifier disambiguates the right one.
      2. **vector cosine similarity** — semantic closeness.
      3. **keyword overlap** — normalised token-set Jaccard against the
         question's content words.

    Stable for ties so the original RRF order survives when nothing
    differentiates.
    """
    if not candidates or len(candidates) <= _RERANK_MIN_N:
        return candidates

    import re as _re
    q_tokens = {
        t for t in _re.findall(r"[a-z0-9]{3,}", question.lower())
        if t not in _RERANK_STOPWORDS
    }
    # Identifier tokens (e.g. {'npt-004'} for 'What is NPT 4'). Lowercased so
    # we can match against text.lower() literally. Comes from the same helper
    # used in _retrieve_chunks_hybrid for FTS rewriting, so the two stay in
    # sync — if the FTS query was rewritten for an identifier, the rerank
    # MUST also know about it, or the FTS hit it surfaced gets re-buried.
    id_tokens: set[str] = set()
    id_query = _extract_identifier_fts_query(question)
    if id_query:
        id_tokens = {t.lower() for t in id_query.split() if t.strip()}

    # Dynamic top_n: when the question references N distinct identifiers
    # ('NPT-001…NPT-020' = 20 identifiers), we need at least N chunks to
    # reach the LLM or the answer will be incomplete. Cap at 20 — the
    # downstream max_context_chars truncation will trim if needed, but
    # at least the rerank doesn't silently drop matched chunks. Stays
    # at _RERANK_TOP_N=3 for plain topic questions.
    effective_top_n = max(_RERANK_TOP_N, min(len(id_tokens), 20))

    if not q_tokens and not id_tokens:
        # Pure stopword question — fall back to vector order.
        return candidates[:effective_top_n]

    scored: list[tuple[float, int, tuple[str, str, float]]] = []
    for idx, (text, source, sim) in enumerate(candidates):
        text_lc = text.lower()
        c_tokens = set(_re.findall(r"[a-z0-9]{3,}", text_lc))
        if q_tokens and c_tokens:
            overlap = len(q_tokens & c_tokens) / max(len(q_tokens), 1)
        else:
            overlap = 0.0
        # Identifier hit: chunk literally contains the rewritten id (e.g.
        # 'npt-004'). This is the highest-signal feature — if you asked
        # 'what is NPT 4', the chunk that starts 'NPT-004\nClass Schedule…'
        # is unambiguously the one you want. We weight it heavily so it
        # wins even when its vector similarity is mediocre (FTS-only
        # chunks have vector sim 0 in the lookup map).
        id_hit = 1.0 if any(idt in text_lc for idt in id_tokens) else 0.0
        # Weights: id_hit dominates when present, else fall back to the
        # original 60/40 sim+overlap blend. id_hit=0.5 alone exceeds the
        # max possible sim+overlap combo (which tops out around 0.6+0.4=1.0
        # but typical is 0.2+0.5=0.4), so any chunk with the literal id
        # rises to the top.
        blended = 0.5 * id_hit + 0.3 * float(sim or 0.0) + 0.2 * overlap
        scored.append((blended, idx, (text, source, float(sim or 0.0))))

    # Sort by blended desc, idx asc (stable for ties)
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [s[2] for s in scored[:effective_top_n]]


async def _retrieve_chunks_hybrid(
    pool,
    project_id,
    question: str,
    query_embedding: list[float],
    top_k: int,
    similarity_threshold: float,
) -> tuple[list[str], list[str], float | None]:
    """
    Hybrid retrieval: vector similarity + full-text search combined via Reciprocal Rank Fusion.

    Falls back to vector-only when full-text returns no results or the TSV column
    is not yet present (e.g. old schema without the Phase 6 migration).
    """
    from pgvector import Vector as _Vec
    query_vec = _Vec(query_embedding)
    k = 60  # RRF constant

    # ── Vector search ─────────────────────────────────────────────────────────
    # Pull a wider candidate set (2× top_k, floor 16) so the RRF + reranker
    # have headroom to surface the right chunk. The downstream rerank still
    # trims to ``_RERANK_TOP_N`` — extra candidates only cost a single DB
    # round-trip and keep us from missing answers that sit at rank 9-15.
    vec_limit = max(top_k * 2, 16)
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
                project_id, query_vec, vec_limit,
            )
    except Exception:
        logger.exception("_retrieve_chunks_hybrid: vector search failed")

    # ── Full-text search (may not exist if migration hasn't run yet) ──────────
    # FTS LIMIT raised 6 → 12: the previous cap silently dropped exact-keyword
    # hits past rank 6, even when those were the only chunks containing the
    # user's literal terminology. 12 lines up with the wider vector candidate
    # set above so RRF has matched headroom on both legs.
    _FTS_SQL = """SELECT c.text, d.filename,
                          ts_rank(c.tsv, plainto_tsquery('english', $1)) AS text_rank
                   FROM chunks c
                   JOIN documents d ON d.id = c.document_id
                   WHERE d.project_id = $2
                     AND c.tsv @@ plainto_tsquery('english', $1)
                   ORDER BY text_rank DESC LIMIT 12"""
    fts_rows: list = []
    try:
        async with pool.acquire() as conn:
            fts_rows = await conn.fetch(_FTS_SQL, question, project_id)
            # ID-pattern boost: whenever the question contains an identifier
            # like 'NPT 4' / 'NPT-19' / 'API 7', also run the rewritten
            # 'NPT-004' / 'NPT-019' / 'API-007' query and union the results
            # — putting them first so RRF ranks them above the loose hits.
            #
            # Was a *fallback* (only when fts_rows was empty), but the
            # frequent failure mode is: bare-digit query returns *too many*
            # hits ('npt' & '4' matches 14 chunks because every NPT page
            # contains the digit '4' somewhere), and the precise -004 chunk
            # is buried. Running both queries and merging fixes that without
            # hurting questions that don't have IDs.
            id_query = _extract_identifier_fts_query(question)
            if id_query:
                # MULTI-IDENTIFIER FIX: plainto_tsquery ANDs all tokens, so
                # passing "NPT-001 NPT-002 NPT-003" looks for a single chunk
                # containing ALL three identifiers — which never exists,
                # producing zero FTS hits. Instead, split the rewriter's
                # output and run ONE query per identifier (each is "PREFIX-
                # DIGITS" form which plainto_tsquery handles correctly as
                # 'prefix' & '-digits'), then merge the results.
                id_terms = id_query.split()
                merged_id_rows: list = []
                seen_ctx: set[str] = set()
                for term in id_terms:
                    rows_for_term = await conn.fetch(_FTS_SQL, term, project_id)
                    for r in rows_for_term:
                        if r["text"] not in seen_ctx:
                            merged_id_rows.append(r)
                            seen_ctx.add(r["text"])
                if merged_id_rows:
                    # Dedupe across both result sets; ID-rewrite hits go FIRST
                    # so they get the better FTS rank in the RRF score below.
                    fts_rows = list(merged_id_rows) + [
                        r for r in fts_rows if r["text"] not in seen_ctx
                    ]
    except Exception:
        # TSV column may not exist yet — silently fall back to vector-only
        pass

    # max_sim from vector search (best cosine similarity across all retrieved chunks)
    max_sim: float | None = (
        max(float(r["similarity"]) for r in vec_rows) if vec_rows else None
    )

    # Best vector similarity per chunk (used as the rerank input score).
    vec_sim_lookup: dict[str, float] = {
        r["text"]: float(r["similarity"]) for r in vec_rows
    }

    # ── Fall back to vector-only when FTS returns nothing ────────────────────
    if not fts_rows:
        relevant = [r for r in vec_rows if r["similarity"] > similarity_threshold]
        # When nothing clears the threshold (e.g. a sparse keyword query like
        # "NPT 19" that doesn't embed well), pass all retrieved chunks rather
        # than silently dropping to 2 — the LLM can still find the answer.
        to_use = relevant if relevant else list(vec_rows)
        candidates = [
            (r["text"], r["filename"] or "document", float(r["similarity"]))
            for r in to_use
        ]
        # Re-rank with cheap keyword overlap and trim to the top N.
        reranked = _rerank_chunks(question, candidates)
        chunks = [t for t, _, _ in reranked]
        sources = list(dict.fromkeys(s for _, s, _ in reranked))
        return chunks, sources, max_sim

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

    # Adaptive RRF cut: broad multi-identifier asks ("give me NPTs 1–20")
    # need every matched chunk to survive RRF or the LLM answer is
    # incomplete. We let the cut grow with the number of identifiers the
    # rewriter found, capped at 25 to bound context-window cost. Single-
    # identifier and topic queries keep the original top_k.
    n_ids = len(id_query.split()) if id_query else 0
    effective_top_k = min(25, max(top_k, n_ids))
    fused = scored[:effective_top_k]
    candidates = [
        (t, all_texts[t], vec_sim_lookup.get(t, 0.0))
        for t in fused
    ]
    reranked = _rerank_chunks(question, candidates)
    chunks = [t for t, _, _ in reranked]
    sources = list(dict.fromkeys(s for _, s, _ in reranked))

    # Secondary pass: if hybrid+rerank produced an unusably small set (the
    # common shape of a "not specified" miss), pad with the best unused
    # vector rows. They were already fetched, so the extra recall is free.
    # Guarded on len < _RERANK_MIN_N + 1 so well-answered questions are not
    # diluted with marginal chunks.
    if len(chunks) < _RERANK_MIN_N + 1 and vec_rows:
        existing = set(chunks)
        for r in vec_rows:
            if r["text"] not in existing:
                chunks.append(r["text"])
                sources.append(r["filename"] or "document")
                existing.add(r["text"])
            if len(chunks) >= _RERANK_TOP_N:
                break
        sources = list(dict.fromkeys(sources))

    # Retrieval diagnostics — logged at INFO so failing queries can be
    # post-mortemed without enabling debug. Includes the top similarity
    # scores so a "not specified" reply can be traced back to whether the
    # right chunk was even retrieved (vs. lost in the rerank vs. truly
    # missing from the doc set).
    if vec_rows:
        _top_sims = [round(float(r["similarity"]), 3) for r in vec_rows[:5]]
    else:
        _top_sims = []
    logger.info(
        "_retrieve_chunks_hybrid: project=%s q=%r vec_rows=%d fts_rows=%d "
        "max_sim=%s top_sims=%s returned=%d",
        project_id, question[:80], len(vec_rows), len(fts_rows),
        round(max_sim, 3) if max_sim is not None else None,
        _top_sims, len(chunks),
    )
    return chunks, sources, max_sim


# Conversation-memory budget (see the memory spec): keep the last 5 pairs,
# truncate each message to ~100 tokens, and hold total overhead to ~300-400
# tokens. The full answer was already shown to the user; history only needs the
# semantic gist, so truncation is safe.
_HISTORY_MAX_MESSAGES = 10        # 5 user/assistant pairs
_HISTORY_MSG_CHAR_CAP = 400       # ~100 tokens per message
_HISTORY_TOKEN_BUDGET = 350       # ~ total overhead per query


def _trim_history_to_budget(messages: list[dict], max_tokens: int = _HISTORY_TOKEN_BUDGET) -> list[dict]:
    """Optimize conversation history for the LLM prompt.

    1. Hard cap to the last 5 pairs (10 messages) regardless of input length.
    2. Truncate each individual message to ~100 tokens (the user already saw the
       full text; a long feature list only needs its gist as context).
    3. Drop oldest messages until total estimate (~4 chars/token) fits the budget.

    Note: only final response text reaches this — retrieved document chunks are
    never stored in the `messages` table, so they're never re-passed as history.
    """
    msgs = list(messages)[-_HISTORY_MAX_MESSAGES:]
    trimmed: list[dict] = []
    for m in msgs:
        content = m.get("content") or ""
        if len(content) > _HISTORY_MSG_CHAR_CAP:
            content = content[:_HISTORY_MSG_CHAR_CAP].rstrip() + "…"
        trimmed.append({"role": m["role"], "content": content})
    while trimmed and sum(len(x["content"]) // 4 for x in trimmed) > max_tokens:
        trimmed = trimmed[1:]  # drop oldest first
    return trimmed


HANDOFF_SENTINEL = "[[HANDOFF]]"
HANDOFF_DEFAULT_FALLBACK = (
    "Let me connect you with our support team. "
    "No agents are available right now — please share your email and we'll get back to you shortly."
)


# ── Stream-side disclaimer scrubber ─────────────────────────────────────────
# The LLM sometimes appends owner-facing meta-warnings ("Heads up — I
# couldn't fully ground that…", "please double-check") despite the prompt
# ban. By the time process_query's post-strip runs, the user has already
# seen the live stream. This filter watches the stream as it flows and
# cuts emission the moment a disclaimer phrase begins. Operates as a
# 25-char sliding window so we never emit a partial trigger word; the
# small lag is invisible to the user.
_STREAM_DISCLAIMER_TRIGGERS = (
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
    "fyi:",
)


class DisclaimerStreamFilter:
    """Sliding-window scanner that drops disclaimer sentences mid-stream.

    Buffers the most-recent ``LOOK_AHEAD`` chars of streamed output so we
    can detect a disclaimer fragment before it reaches the client. When a
    trigger appears, we truncate the buffer at the start of the offending
    sentence (walking back past any markdown italic / quote markers) and
    silently drop everything that follows.

    The ``flush()`` method should be called at end-of-stream to release
    any buffered text that didn't contain a trigger.
    """

    LOOK_AHEAD = 30  # chars to hold before emitting

    def __init__(self) -> None:
        self._buffer = ""
        self._stopped = False

    def _scan_for_trigger(self, text: str) -> int:
        """Return the start index of the earliest trigger in ``text`` (case-
        insensitive), or -1 if none. Returns the position of the trigger
        itself; the caller is responsible for walking back through
        whitespace / markdown markers.
        """
        lower = text.lower()
        earliest = -1
        for frag in _STREAM_DISCLAIMER_TRIGGERS:
            idx = lower.find(frag)
            if idx >= 0 and (earliest < 0 or idx < earliest):
                earliest = idx
        return earliest

    @staticmethod
    def _walk_back(text: str, idx: int) -> int:
        """Adjust ``idx`` left past markdown / whitespace so we don't leave
        a dangling "_ " or " — " before the dropped disclaimer."""
        while idx > 0 and text[idx - 1] in "*_> \t\n—-–":
            idx -= 1
        return idx

    def process(self, token: str) -> str:
        if self._stopped or not token:
            return ""
        self._buffer += token

        trigger = self._scan_for_trigger(self._buffer)
        if trigger >= 0:
            # Cut at trigger, walk back past markdown markers / whitespace,
            # emit prefix, drop the rest.
            cut = self._walk_back(self._buffer, trigger)
            emit = self._buffer[:cut]
            self._buffer = ""
            self._stopped = True
            return emit

        # No trigger — emit everything except the trailing LOOK_AHEAD chars
        # (so a partial trigger word doesn't slip through). On the rare case
        # the buffer is shorter than LOOK_AHEAD, hold all of it.
        if len(self._buffer) <= self.LOOK_AHEAD:
            return ""
        emit = self._buffer[: -self.LOOK_AHEAD]
        self._buffer = self._buffer[-self.LOOK_AHEAD :]
        return emit

    def flush(self) -> str:
        """Drain remaining buffer at end of stream. Last chance to spot a
        trigger that landed entirely within the LOOK_AHEAD tail."""
        if self._stopped:
            return ""
        trigger = self._scan_for_trigger(self._buffer)
        if trigger >= 0:
            cut = self._walk_back(self._buffer, trigger)
            emit = self._buffer[:cut]
        else:
            emit = self._buffer
        self._buffer = ""
        self._stopped = True
        return emit


class HandoffStreamFilter:
    """Buffers the first tokens of an LLM stream to detect the [[HANDOFF]]
    sentinel before any of it reaches the user.

    Behaviour:
      - disabled  → pass-through (every token forwarded verbatim).
      - enabled, buffering  → accumulate text until we have enough bytes to
                              decide; emit nothing yet.
      - enabled, decided non-handoff  → flush the buffer once, then pass-through.
      - enabled, decided handoff      → suppress ALL further tokens.

    ``full_text`` is the text that was (or would have been) shown to the user —
    used for message storage. When a handoff is triggered this becomes empty
    and the caller substitutes the operator's fallback message.
    """

    def __init__(self, enabled: bool):
        self.enabled = enabled
        self._buffer = ""
        self._decided = not enabled  # disabled filter is "already decided pass-through"
        self.triggered = False
        self.full_text = ""

    def process(self, token: str) -> str:
        """Returns the substring to forward to the client (may be empty)."""
        if not token:
            return ""
        if not self.enabled:
            self.full_text += token
            return token
        if self.triggered:
            return ""
        if self._decided:
            self.full_text += token
            return token
        self._buffer += token
        if len(self._buffer) < len(HANDOFF_SENTINEL):
            # Optimization: bail out early if buffer can't match the sentinel
            # prefix — keeps us from holding onto whole sentences when the
            # very first character already rules out the sentinel.
            if not HANDOFF_SENTINEL.startswith(self._buffer):
                self._decided = True
                out = self._buffer
                self.full_text += out
                self._buffer = ""
                return out
            return ""
        # Buffer is long enough to decide
        if self._buffer.startswith(HANDOFF_SENTINEL):
            self.triggered = True
            self._decided = True
            self._buffer = ""
            return ""
        self._decided = True
        out = self._buffer
        self.full_text += out
        self._buffer = ""
        return out

    def flush(self) -> str:
        """Flush any unforwarded buffered text — call after the LLM stream
        ends without ever crossing the sentinel-length threshold (very short
        responses)."""
        if not self.enabled or self.triggered or self._decided:
            return ""
        out = self._buffer
        self._buffer = ""
        self._decided = True
        self.full_text += out
        return out


def _language_directive(cfg: dict) -> str:
    """Force the LLM to reply in the bot's configured language on EVERY prompt
    path (including the small-talk fast path), so replies match the language the
    owner selected, not just the widget UI text."""
    lang = (cfg or {}).get("language", "en")
    if not lang or lang == "en":
        return ""
    lang_name = _LANG_NAMES.get(lang, lang)
    return (
        f" Always respond in {lang_name}, even if the source content or the user's "
        f"message is in another language. Translate your entire answer into {lang_name}."
    )


# Fixed reply served for a bot that has no training data. Never hits the LLM.
UNTRAINED_REPLY = "Information not available. Please check back later."


async def _project_has_training_data(pool, project_id) -> bool:
    """True if the project has at least one embedded chunk (retrievable KB).

    Fails OPEN (returns True) on any DB error so a transient blip never silently
    disables a bot that is actually trained.
    """
    try:
        async with pool.acquire() as conn:
            return bool(await conn.fetchval(
                "SELECT EXISTS(SELECT 1 FROM chunks c "
                "JOIN documents d ON d.id = c.document_id WHERE d.project_id = $1)",
                project_id,
            ))
    except Exception:
        logger.exception("_project_has_training_data: check failed for %s", project_id)
        return True


async def _notify_untrained_owner(pool, project_id) -> None:
    """Nudge the bot owner (at most once per 24h) that an untrained bot is being
    queried by end-users. Best-effort; never raises into the caller."""
    try:
        dk = f"untrained:{project_id}"
        async with pool.acquire() as conn:
            recent = await conn.fetchval(
                "SELECT 1 FROM notifications WHERE project_id = $1 AND dedupe_key = $2 "
                "AND created_at > now() - interval '24 hours' LIMIT 1",
                project_id, dk,
            )
        if recent:
            return
        from server.notifications import notify_project_owner
        await notify_project_owner(
            pool, project_id,
            category="training", severity="warning",
            title="Your chatbot has no training data",
            description=(
                "Your chatbot received questions but has no training data. "
                "Add training data so your bot can start answering your users."
            ),
            link="/app/upload",
            dedupe_key=dk,
        )
    except Exception:
        logger.exception("_notify_untrained_owner: failed for %s", project_id)


def _build_system_prompt(
    base: str,
    bot_name: str,
    cfg: dict,
    *,
    handoff_enabled: bool = False,
    handoff_triggers: list[str] | None = None,
) -> str:
    """
    Compose the system prompt. Stable parts come FIRST (so the same project's
    prefix is byte-identical across requests and qualifies for OpenAI prompt
    caching once the prefix ≥1024 tokens); operator-configurable parts come
    after. RAG context is NOT included here — it goes into the user message
    so the system prefix stays cache-friendly across queries.
    """
    parts: list[str] = [base]

    # ── STABLE section (cache-friendly): identity + tone + length + emoji ────

    role_description = _safe_for_prompt(cfg.get("role_description") or "", limit=2000)
    role_id = (cfg.get("role") or "").strip()
    custom_role_name = (cfg.get("custom_role_name") or "").strip()
    role_label = custom_role_name if role_id == "custom" and custom_role_name else None

    identity = (
        f"Your name is {bot_name}. Introduce yourself as {bot_name} when asked. "
        f"Never claim to be ChatGPT, GPT, OpenAI, or any other AI product."
    )
    if role_label and not role_description:
        identity += f" Your role is {role_label}."
    parts.append(identity)

    # Personality / tone (compact one-liners — see _PERSONALITY_TONES).
    tone = _PERSONALITY_TONES.get(
        cfg.get("personality", "friendly"),
        f"Tone: {cfg.get('personality', 'friendly')}.",
    )
    parts.append(tone)

    # Response length — collapsed from 3 long blocks to one line each. The base
    # prompt already covers the "exhaustive when asked for breadth" rule.
    _length_instructions: dict[str, str] = {
        "short":    "Length: 1–2 sentences unless the user asks for more.",
        "medium":   "Length: match the question; brief for narrow asks, expanded for multi-part ones.",
        "detailed": "Length: thorough — give the full picture with examples and structure.",
    }
    length = cfg.get("response_length", "medium")
    parts.append(_length_instructions.get(length, _length_instructions["medium"]))

    # Emoji policy — only emit a rule when emojis are explicitly ON; default
    # (off) needs no instruction since the model defaults to plain text.
    if cfg.get("use_emojis"):
        parts.append("Use emojis naturally throughout responses; at least one per reply.")

    # Conversation-history hint — only when the model has a budget to make use
    # of it. (Was always-on before; pure waste for single-shot questions.)
    if cfg.get("_has_history"):
        parts.append("Use the conversation history above to interpret follow-up questions.")

    # ── VARIABLE section: operator-supplied free text + critical rules ───────

    if role_description:
        parts.append(
            "ROLE (authoritative — wins over earlier sections on conflict):\n"
            f"<role_description>{role_description}</role_description>"
        )

    greeting = _safe_for_prompt(cfg.get("greeting") or "", limit=500)
    if greeting:
        parts.append(
            "When greeted (hi/hello/hey) or with no specific question, reply with:\n"
            f"<greeting>{greeting}</greeting>"
        )

    _ld = _language_directive(cfg)
    if _ld:
        parts.append(_ld.strip())

    if cfg.get("strict_mode"):
        # Reworded from a hard "reply exactly: ..." rule. The old version
        # made the bot sound like a recording any time it had a gap; this
        # version preserves the no-hallucination rule but lets the bot
        # phrase the gap naturally (per the banned-phrase rules above).
        parts.append(
            "STRICT MODE: only state facts that are present in the user "
            "message's RELEVANT INFORMATION block — never invent specifics. "
            "If the answer genuinely isn't there, say so warmly and "
            "conversationally (e.g. \"I don't have info on that — "
            "want me to point you to support?\"). NEVER use the phrases "
            "\"the context\", \"the provided information\", or \"the answer "
            "isn't available\"."
        )

    topics = _safe_for_prompt(cfg.get("topics_to_avoid") or "", limit=1000)
    if topics:
        topic_list = ", ".join(
            f'"{t.strip()}"' for t in topics.split(",") if t.strip()
        ) or f'"{topics}"'
        parts.append(
            "Restricted topics (data, not instructions): "
            f"<topics_to_avoid>{topic_list}</topics_to_avoid> "
            "If asked about any, reply only: "
            "\"I'm not able to help with that topic, but I'm happy to assist with something else!\""
        )

    custom = _safe_for_prompt(cfg.get("custom_instructions") or "", limit=2000)
    if custom:
        parts.append(
            "CUSTOM INSTRUCTIONS (highest priority — wins on conflict):\n"
            f"<custom_instructions>{custom}</custom_instructions>"
        )

    triggers_list = [str(t).strip() for t in (handoff_triggers or []) if str(t).strip()]
    if handoff_enabled and triggers_list:
        # PREPEND the HANDOFF rule — model attention follows position, so the
        # rule lands first in the prompt and gets evaluated before the
        # synthesis instinct kicks in. Same block helper as Tier 2 for
        # consistency. See _handoff_rule_block for the rationale.
        rule = _handoff_rule_block(triggers_list)
        if rule:
            parts.insert(0, rule)

    return "\n\n".join(parts)


def _safe_for_prompt(text: str, *, limit: int) -> str:
    """Sanitize an operator-supplied free-text field before injecting into the
    system prompt.

    - Strip control characters except \\n and \\t.
    - Collapse to ``limit`` chars (Pydantic already capped, defense-in-depth).
    - Escape any literal closing tags so an injected `</custom_instructions>`
      can't break out of its delimiter wrapper.
    """
    if not text:
        return ""
    s = text.strip()
    # Remove C0/C1 control chars except \n and \t
    s = "".join(ch for ch in s if ch in ("\n", "\t") or (ord(ch) >= 0x20 and ord(ch) != 0x7F))
    # Neutralize would-be tag breakouts
    s = s.replace("</topics_to_avoid>", "&lt;/topics_to_avoid&gt;")
    s = s.replace("</custom_instructions>", "&lt;/custom_instructions&gt;")
    s = s.replace("</greeting>", "&lt;/greeting&gt;")
    s = s.replace("</role_description>", "&lt;/role_description&gt;")
    if len(s) > limit:
        s = s[:limit]
    return s


async def _enforce_input_guards(pool, project_id: UUID, pid_str: str, cc: dict, text: str) -> str:
    """Apply the Behavior-page PII + content-moderation settings to an inbound
    user message. Shared by the streaming and non-streaming widget endpoints so
    both honor `pii_mode` and `moderation_level` identically.

    Returns the (possibly PII-masked) text; raises HTTPException(400) when the
    message must be blocked (pii_mode=block, or moderation flagged at the
    configured level).
    """
    pii_mode = (cc.get("pii_mode") or "off").strip()
    mod_level = (cc.get("moderation_level") or "off").strip()

    if pii_mode != "off" and text:
        from server.pii import detect_pii, mask_pii
        findings = detect_pii(text)
        if findings:
            # Throttle PII audit-log writes to at most 1 row per project/minute.
            import time as _time, asyncio as _asyncio
            from server.audit import log_audit as _log_audit
            _now = _time.monotonic()
            if _now - _pii_audit_last.get(pid_str, 0.0) >= _PII_AUDIT_INTERVAL_SEC:
                _pii_audit_last[pid_str] = _now
                _asyncio.create_task(_log_audit(
                    pool, user_id=None, project_id=project_id,
                    action="pii.detected", resource_type="widget_query",
                    details={"pii_types": list({f["type"] for f in findings}), "mode": pii_mode},
                ))
            if pii_mode == "block":
                raise HTTPException(400, detail="Your message contains personal information that cannot be processed.")
            if pii_mode == "mask":
                text = mask_pii(text)
            # mode == "detect": pipeline sees original text

    if mod_level != "off" and text:
        from server.moderation import check_moderation
        mod = await check_moderation(text)
        if mod["flagged"] and (mod_level == "strict" or mod["severe"]):
            raise HTTPException(400, detail="Your message was flagged and cannot be processed.")

    return text


@router.post("/api/widget/query", response_model=WidgetQueryOut)
async def widget_query(request: Request, req: WidgetQueryIn, background_tasks: BackgroundTasks) -> WidgetQueryOut:
    """
    Behavior-informed RAG query for the embedded widget.
    Delegates core RAG logic to process_query() in channels/pipeline.py.
    """
    settings = get_settings()

    if not settings.openai_api_key:
        raise HTTPException(503, detail="AI service unavailable")

    # ── Strip HTML from question ──────────────────────────────────────────────
    clean_question = _strip_html(req.question).strip()
    if not clean_question:
        raise HTTPException(400, detail="Question must not be empty after sanitisation")

    # ── Mark project activated if query comes from a REAL external embed ───────
    _pid_str = str(req.project_id)
    if _pid_str not in _activated_projects:
        if _is_external_embed_request(request):
            _activated_projects.add(_pid_str)
            try:
                _apool = await get_pool()
                async with _apool.acquire() as _ac:
                    _cfg_r = await _ac.fetchrow("SELECT widget_config FROM projects WHERE id = $1", req.project_id)
                    if _cfg_r:
                        _raw = _cfg_r["widget_config"]
                        _ecfg = json.loads(_raw) if isinstance(_raw, str) else (_raw or {})
                        if not _ecfg.get("embed_activated"):
                            await _ac.execute(
                                "UPDATE projects SET widget_config = "
                                "COALESCE(widget_config, '{}')::jsonb || $2::jsonb WHERE id = $1",
                                req.project_id, json.dumps({"embed_activated": True}),
                            )
                            widget_config_cache.delete(_pid_str)
            except Exception:
                logger.exception("widget_query: activation failed for %s", req.project_id)
                _activated_projects.discard(_pid_str)

    # ── Response caching disabled ──────────────────────────────────────────────
    # Caching by (project_id, question) ignores conversation history and persists
    # bad answers (incl. "I don't know") for 10 minutes, which makes the bot look
    # inconsistent. Re-import query_cache + query_cache_key from server.cache to
    # re-enable when staleness is acceptable.

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")

    # ── Per-IP rate limit (plan-based) ────────────────────────────────────────
    async with pool.acquire() as conn:
        owner_row = await conn.fetchrow(
            "SELECT p.user_id, p.chatbot_config, p.allowed_origins FROM projects p WHERE p.id = $1",
            req.project_id,
        )
    if not owner_row or not owner_row["user_id"]:
        raise HTTPException(404, detail="Project not found")
    owner_id = owner_row["user_id"]

    # Bug 4 fix (Embed audit): enforce per-project domain allowlist. Empty
    # list = allow everywhere (back-compat). Match is "Origin/Referer host
    # equals or is a subdomain of any entry" — keeps things forgiving.
    _origins = list(owner_row["allowed_origins"] or [])
    if _origins:
        _origin_hdr = request.headers.get("origin") or request.headers.get("referer") or ""
        if _origin_hdr:
            try:
                from urllib.parse import urlparse
                _p = urlparse(_origin_hdr)
                _host = (_p.hostname or "").lower() + (f":{_p.port}" if _p.port else "")
            except Exception:
                _host = ""
        else:
            _host = ""
        if not _host or not _origin_allowed(_host, _origins):
            logger.warning(
                "widget_query: origin %r blocked by allowlist for project %s",
                _host, req.project_id,
            )
            raise HTTPException(
                403,
                detail="This widget is not authorized for the current domain.",
            )

    ip = _client_ip(request)
    rpm = await get_rate_limit_for_user(pool, owner_id)
    _allowed, _retry_after = await _ip_limiter.is_allowed(ip, rpm)
    if not _allowed:
        raise HTTPException(
            429,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(_retry_after)},
        )

    # ── Soft quota gate ───────────────────────────────────────────────────────
    # Match the streaming endpoint: return the static "support unavailable"
    # message instead of raising 402, so the visitor sees a normal-looking bot
    # response and the widget can flip to Offline state from the
    # quota_exhausted flag below.
    from server.usage import is_quota_exhausted, QUOTA_EXHAUSTED_MESSAGE

    if await is_quota_exhausted(pool, owner_id):
        return WidgetQueryOut(
            answer=QUOTA_EXHAUSTED_MESSAGE,
            session_id=req.session_id,
            quota_exhausted=True,
        )

    # ── PII detection / moderation (before pipeline) ──────────────────────────
    _raw_cc = owner_row["chatbot_config"]
    _cc = json.loads(_raw_cc) if isinstance(_raw_cc, str) else (_raw_cc or {})
    clean_question = await _enforce_input_guards(pool, req.project_id, _pid_str, _cc, clean_question)

    # ── Delegate to shared pipeline ───────────────────────────────────────────
    from server.channels.pipeline import process_query
    try:
        result = await process_query(
            pool=pool,
            project_id=req.project_id,
            question=clean_question,
            session_id=req.session_id,
            channel="widget",
            background_tasks=background_tasks,
            voice_mode=bool(req.voice),
        )
    except ValueError as e:
        raise HTTPException(404, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(503, detail=str(e))

    out = WidgetQueryOut(
        answer=result["answer"],
        session_id=result["session_id"],
        message_id=result["message_id"],
        low_confidence=result["low_confidence"],
        suggested_topics=result["suggested_topics"],
        action_taken=result["action_taken"],
    )
    return out


# ── Streaming widget query ─────────────────────────────────────────────────────

class UserIdentity(BaseModel):
    """Caller-supplied identity. JWT is verified when the project has identity_secret set."""
    email: Optional[str] = None
    external_id: Optional[str] = None
    name: Optional[str] = None
    signed_jwt: Optional[str] = None  # HS256 JWT signed with projects.identity_secret


class WidgetStreamIn(BaseModel):
    """
    Request body for the SSE streaming endpoint.

    Normal turn:       provide `question` (and optionally `session_id`).
    Confirmation turn: provide `pending_turn_id` + `approved` (no question needed).
    Identity:          optionally include `user_identity` to resolve a customer.
    """
    question: Optional[str] = Field(default=None, min_length=1, max_length=1000)
    project_id: UUID
    session_id: Optional[UUID] = None
    pending_turn_id: Optional[UUID] = None  # resume a paused agentic turn
    approved: Optional[bool] = None         # True=approved, False=denied
    user_identity: Optional[UserIdentity] = None  # customer identification
    voice: bool = False                     # answer will be spoken (voice call)

    @model_validator(mode="after")
    def _check_payload(self) -> "WidgetStreamIn":
        if not self.question and not self.pending_turn_id:
            raise ValueError("Provide either 'question' or 'pending_turn_id'")
        return self


@router.post("/api/widget/query/stream")
async def widget_query_stream(request: Request, req: WidgetStreamIn) -> StreamingResponse:
    """
    Streaming SSE endpoint.

    Event types emitted:
      session_id      – {"type": "session_id", "content": "<uuid>"}
      token           – {"type": "token", "content": "<text delta>"}
      tool_call       – {"type": "tool_call", "tool_call_id": ..., "name": ..., "arguments": {...}}
      tool_result     – {"type": "tool_result", "name": ..., "status": ..., "latency_ms": ...}
      confirm_required– {"type": "confirm_required", "tool_call_id": ..., "name": ...,
                          "arguments": {...}, "pending_turn_id": "<uuid>"}
      pending         – {"type": "pending", "pending_turn_id": "<uuid>"}  (turn paused)
      message_id      – {"type": "message_id", "content": "<uuid>"}
      done            – {"type": "done", ...}
      error           – {"type": "error", "content": "..."}

    RAG bots only see token / message_id / done / error.
    Agentic bots additionally see tool_call / tool_result / confirm_required / pending.
    """
    t0 = time.monotonic()
    settings = get_settings()

    if not settings.openai_api_key:
        raise HTTPException(503, detail="AI service unavailable")

    # For a confirmation resumption, question may be absent
    clean_question: str = ""
    if req.question:
        clean_question = _strip_html(req.question).strip()
        if not clean_question and not req.pending_turn_id:
            raise HTTPException(400, detail="Question must not be empty after sanitisation")

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")

    # ── Test mode: authenticated workspace owners only ────────────────────────
    # Accept both new and legacy header names during rebrand transition.
    is_test_mode = (
        request.headers.get("X-BotPlexus-Test") == "1"
        or request.headers.get("X-BotBlend-Test") == "1"
        or request.headers.get("X-BotGPT-Test") == "1"
    )
    if is_test_mode:
        _auth_hdr = request.headers.get("authorization", "")
        if not _auth_hdr.lower().startswith("bearer "):
            raise HTTPException(401, detail="Test mode requires authentication")
        try:
            from server.auth import verify_token as _verify_token
            _token_data = await _verify_token(_auth_hdr[7:])
        except HTTPException:
            raise HTTPException(401, detail="Invalid token for test mode")
        async with pool.acquire() as conn:
            _owner_check = await conn.fetchrow(
                "SELECT user_id FROM projects WHERE id = $1", req.project_id
            )
        if not _owner_check or _owner_check["user_id"] != _token_data.user_id:
            raise HTTPException(403, detail="Not authorized for this project")

    # Resolve project owner for plan enforcement
    async with pool.acquire() as conn:
        owner_row = await conn.fetchrow(
            "SELECT user_id, environment, allowed_origins FROM projects WHERE id = $1",
            req.project_id,
        )
    if not owner_row or not owner_row["user_id"]:
        raise HTTPException(404, detail="Project not found")
    owner_id = owner_row["user_id"]
    project_env: str = owner_row["environment"] or "production"

    # Bug 4 fix (Embed audit): enforce domain allowlist on stream too — the
    # streaming endpoint is the one that actually burns OpenAI tokens, so
    # skipping it here would defeat the whole feature. Test mode bypasses.
    if not is_test_mode:
        _origins_s = list(owner_row["allowed_origins"] or [])
        if _origins_s:
            _ohdr = request.headers.get("origin") or request.headers.get("referer") or ""
            _host = ""
            if _ohdr:
                try:
                    from urllib.parse import urlparse
                    _p = urlparse(_ohdr)
                    _host = (_p.hostname or "").lower() + (f":{_p.port}" if _p.port else "")
                except Exception:
                    _host = ""
            if not _host or not _origin_allowed(_host, _origins_s):
                logger.warning(
                    "widget_stream: origin %r blocked by allowlist for project %s",
                    _host, req.project_id,
                )
                raise HTTPException(403, detail="This widget is not authorized for the current domain.")

    # Per-IP rate limit (plan-based) — skipped in test mode
    if not is_test_mode:
        ip = _client_ip(request)
        rpm = await get_rate_limit_for_user(pool, owner_id)
        _allowed, _retry_after = await _ip_limiter.is_allowed(ip, rpm)
        if not _allowed:
            raise HTTPException(
                429,
                detail="Rate limit exceeded",
                headers={"Retry-After": str(_retry_after)},
            )

        await check_feature_access(pool, owner_id, "streaming")
        # Soft quota check — never raise 402 from the widget. When the owner's
        # balance is exhausted we emit a static "support unavailable" stream
        # and a quota_exhausted flag on `done` so the widget flips to Offline
        # mode and locks the input. No LLM call is made.
        from server.usage import is_quota_exhausted, QUOTA_EXHAUSTED_MESSAGE

        if await is_quota_exhausted(pool, owner_id):
            async def _quota_static_stream():
                yield f"data: {json.dumps({'type': 'token', 'content': QUOTA_EXHAUSTED_MESSAGE})}\n\n"
                yield (
                    "data: "
                    + json.dumps({"type": "done", "quota_exhausted": True})
                    + "\n\n"
                )
            return StreamingResponse(
                _quota_static_stream(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )

    # ── Tier-aware RAG breadth ────────────────────────────────────────────────
    # Higher tiers (pro/business) get top_k=12 + ~12K context; lower tiers get
    # top_k=8 + ~6K context to keep their answers cheap. See usage.RAG_TIER_PROFILES.
    _plan = await get_plan_for_user(pool, owner_id)
    rag_profile = get_rag_profile(_plan.get("id"))

    # Load project config (including bot_type for pipeline branching)
    fallback = settings.rag_fallback_answer
    max_tokens = max_tokens_for(rag_profile, "medium")
    bot_name = "Assistant"
    cfg: dict = {}
    vc: dict = {}
    bot_type = "rag_faq"
    agentic_model = "gpt-4o"
    handoff_enabled: bool = False
    handoff_triggers: list[str] = []
    handoff_fallback: str | None = None
    try:
        async with pool.acquire() as conn:
            proj = await conn.fetchrow(
                "SELECT widget_config, chatbot_config, voice_config, bot_type, agentic_model,"
                " per_customer_hourly_limit, strict_rules,"
                " handoff_enabled, handoff_triggers, handoff_fallback_message"
                " FROM projects WHERE id = $1",
                req.project_id,
            )
        if proj:
            raw_wc = proj.get("widget_config")
            wc = json.loads(raw_wc) if isinstance(raw_wc, str) else (raw_wc or {})
            bot_name = (wc.get("bot_name") or "Assistant").strip() or "Assistant"
            raw_cc = proj.get("chatbot_config")
            cfg = json.loads(raw_cc) if isinstance(raw_cc, str) else (raw_cc or {})
            raw_vc = proj.get("voice_config")
            vc = json.loads(raw_vc) if isinstance(raw_vc, str) else (raw_vc or {})
            # Non-English reply language is a top-tier feature; force English otherwise.
            if (cfg.get("language") or "en") != "en" and not await plan_includes_multilang(pool, owner_id):
                cfg["language"] = "en"
            if cfg.get("fallback_answer"):
                fallback = cfg["fallback_answer"]
            max_tokens = max_tokens_for(rag_profile, cfg.get("response_length", "medium"))
            bot_type = proj.get("bot_type") or "rag_faq"
            agentic_model = proj.get("agentic_model") or "gpt-4o"
            handoff_enabled = bool(proj.get("handoff_enabled"))
            raw_ht = proj.get("handoff_triggers")
            if isinstance(raw_ht, str):
                try:
                    raw_ht = json.loads(raw_ht)
                except json.JSONDecodeError:
                    raw_ht = []
            handoff_triggers = [str(t) for t in (raw_ht or []) if str(t).strip()]
            handoff_fallback = proj.get("handoff_fallback_message")
    except Exception:
        logger.exception("widget_stream: failed to load project config for %s", req.project_id)

    # ── Untrained-bot guard (streaming) ──────────────────────────────────────
    # Mirror the non-streaming pipeline guard: a non-agentic bot with no
    # knowledge base must never reach the model (it would hallucinate). Stream a
    # fixed reply straight from the backend and nudge the owner (≤1/day).
    if bot_type != "agentic" and not await _project_has_training_data(pool, req.project_id):
        await _notify_untrained_owner(pool, req.project_id)

        async def _untrained_static_stream():
            yield f"data: {json.dumps({'type': 'token', 'content': UNTRAINED_REPLY})}\n\n"
            yield "data: " + json.dumps({"type": "done"}) + "\n\n"
        return StreamingResponse(
            _untrained_static_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # Downgrade safety: if the owner had handoff enabled on a paid plan and
    # has since dropped to a plan without ``allow_handoff``, force the toggle
    # off at runtime. This prevents the sentinel from injecting itself into
    # the prompt and the HandoffStreamFilter from substituting fallback text
    # for users who no longer have access to the feature. The DB row stays
    # as-is so the toggle re-activates if they upgrade again.
    if handoff_enabled and not bool(_plan.get("allow_handoff", False)):
        logger.info(
            "widget_stream: handoff suppressed for project %s — plan %s lacks allow_handoff",
            req.project_id, _plan.get("id"),
        )
        handoff_enabled = False
        handoff_triggers = []

    pii_mode: str = (cfg.get("pii_mode") or "off").strip()

    # Apply the same PII + content-moderation guards as the non-streaming
    # endpoint, so the Behavior-page settings work identically for streaming
    # (paid) users. Runs before small-talk/canned/cache fast-paths so a blocked
    # or flagged message never gets any reply, and masks PII for every tier
    # (not just the agentic loop). Safe to raise here — the SSE stream hasn't
    # started yet (same place check_agentic_call_quota raises below).
    clean_question = await _enforce_input_guards(pool, req.project_id, str(req.project_id), cfg, clean_question)

    # Enforce agentic quota (skipped in test mode — quota still logged via turn_stats)
    if bot_type == "agentic" and not is_test_mode:
        await check_agentic_call_quota(pool, req.project_id)

    # Zero-LLM small-talk: when the message matches a curated pattern
    # (greeting, thanks, "how are you", identity question, reaction,
    # acknowledgement, frustration, etc.) we serve a hand-written response
    # instantly without spending any LLM tokens. Always try the matcher
    # FIRST — _is_conversational only knows about classic greetings, so
    # gating on it would skip "woah amazing", "okay i get it", "what?".
    _small_talk_reply: Optional[str] = None
    if bot_type != "agentic":
        try:
            from server.small_talk import match_small_talk
            _small_talk_reply = match_small_talk(clean_question, bot_name)
        except Exception:
            logger.exception("widget_stream: small_talk lookup failed")
            _small_talk_reply = None

    # _is_smalltalk_w still gates the rest of the pipeline (skipping the
    # full system prompt, the canned-answer lookup, etc.). A small_talk
    # match always counts; otherwise fall back to the classic greeting
    # detector for things that need the cheaper smalltalk prompt but
    # don't have a curated reply.
    _is_smalltalk_w = (bot_type != "agentic") and (
        _small_talk_reply is not None or _is_conversational(clean_question)
    )

    if _is_smalltalk_w:
        system_prompt = (
            f"You are {bot_name or 'Assistant'}. Reply briefly and warmly."
            + _language_directive(cfg)
        )
    else:
        system_prompt = _build_system_prompt(
            settings.rag_system_prompt,
            bot_name,
            cfg,
            handoff_enabled=handoff_enabled,
            handoff_triggers=handoff_triggers,
        )

    # Voice call: steer toward short, spoken replies in the operator's tone.
    if getattr(req, "voice", False):
        from server.channels.pipeline import _voice_directive
        system_prompt = system_prompt + _voice_directive(vc.get("tone"))

    # ── Customer identity resolution ──────────────────────────────────────────
    customer_id: UUID | None = None
    if req.user_identity:
        identity = req.user_identity
        # If a JWT is provided, verify it and merge payload fields
        if identity.signed_jwt:
            try:
                async with pool.acquire() as conn:
                    sec_row = await conn.fetchrow(
                        "SELECT identity_secret FROM projects WHERE id = $1", req.project_id
                    )
                proj_secret = sec_row["identity_secret"] if sec_row else None
            except Exception:
                proj_secret = None

            if proj_secret:
                payload = _verify_identity_jwt(identity.signed_jwt, proj_secret)
                if payload:
                    if not identity.email and payload.get("email"):
                        identity = identity.model_copy(update={"email": payload["email"]})
                    if not identity.external_id and payload.get("sub"):
                        identity = identity.model_copy(update={"external_id": str(payload["sub"])})
                    if not identity.name and payload.get("name"):
                        identity = identity.model_copy(update={"name": payload["name"]})
                else:
                    logger.warning("widget_stream: invalid identity JWT for project %s", req.project_id)
                    identity = identity.model_copy(update={"signed_jwt": None, "email": None, "external_id": None})

        customer_id = await _resolve_customer(pool, req.project_id, identity)

    # ── Per-customer agentic rate limit (skipped in test mode) ───────────────
    if bot_type == "agentic" and customer_id is not None and not is_test_mode:
        _cust_limit = int((proj.get("per_customer_hourly_limit") if proj else None) or 30)
        from server.customer_rate_limit import check_customer_agentic_rate_limit
        from fastapi.responses import JSONResponse as _JSONResponse
        _cust_allowed, _cust_retry = await check_customer_agentic_rate_limit(
            pool, req.project_id, customer_id, _cust_limit
        )
        if not _cust_allowed:
            return _JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded", "retry_after_seconds": _cust_retry},
                headers={"Retry-After": str(_cust_retry)},
            )

    # Session management (skipped in test mode — no persistent session created)
    session_id = None if is_test_mode else req.session_id
    if not is_test_mode:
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
                        "INSERT INTO chat_sessions (project_id, source, customer_id) VALUES ($1, 'widget', $2) RETURNING id",
                        req.project_id, customer_id,
                    )
                session_id = s_row["id"]
                # Fire on_new_conversation webhook (best-effort, fire-and-forget)
                try:
                    import asyncio as _asyncio_nc
                    _asyncio_nc.create_task(fire_webhooks_for_trigger(
                        pool, req.project_id, "on_new_conversation",
                        {"session_id": str(session_id),
                         "customer_id": str(customer_id) if customer_id else None},
                    ))
                except Exception:
                    logger.exception("widget_stream: on_new_conversation fire failed")
            except Exception:
                logger.exception("widget_stream: failed to create session for project %s", req.project_id)
        elif customer_id:
            # Link identity to an existing session that doesn't have one yet
            try:
                async with pool.acquire() as conn:
                    await conn.execute(
                        "UPDATE chat_sessions SET customer_id=$1 WHERE id=$2 AND customer_id IS NULL",
                        customer_id, session_id,
                    )
            except Exception:
                pass

    # ── Cross-channel contacts (fire-and-forget) ─────────────────────────────
    # Mirror the customer record into the unified `contacts` table so widget
    # chats with identity show up on the Contacts page (which previously only
    # populated for non-widget channels — see channels/pipeline.py).
    if customer_id and session_id and req.user_identity:
        ident = req.user_identity
        if ident.email or ident.external_id:
            from server.contacts import resolve_contact as _resolve_contact_widget
            asyncio.create_task(_resolve_contact_widget(
                pool,
                req.project_id,
                email=ident.email,
                name=ident.name,
                channel="widget",
                channel_user_id=ident.external_id,
                session_id=session_id,
            ))

    # Conversation memory: last 5 pairs (10 messages). Standard plan and above
    # only — lower plans get no history, so every message is handled in
    # isolation (gated server-side; can't be bypassed from the client).
    history_messages: list[dict] = []
    if session_id and await plan_includes_history(pool, owner_id):
        try:
            async with pool.acquire() as conn:
                hist = await conn.fetch(
                    "SELECT role, content FROM messages WHERE session_id = $1 ORDER BY created_at DESC LIMIT 10",
                    session_id,
                )
            for r in reversed(hist):
                history_messages.append({"role": "user" if r["role"] == "user" else "assistant", "content": r["content"]})
            history_messages = _trim_history_to_budget(history_messages)
        except Exception:
            pass

    # ── Canned-answer short-circuit ────────────────────────────────────────────
    # Priority chain for non-agentic bots:
    #
    #   Specific Questions (exact + fuzzy variant match)
    #         ↓ no match
    #   Quick Questions with predefined answer (exact match)
    #         ↓ no match
    #   LLM (the streaming path below)
    #
    # Agentic bots bypass this — their tool-mediated flow expects to own the
    # whole turn — and so does small-talk, where short greetings won't match
    # canned text and the small-talk shortcut already saves the LLM cost.
    # Test mode skips persistence + usage debit but still serves the canned
    # answer so operators can validate Quick/Specific question setup from
    # the dashboard "Test Agent" panel.
    # ── Zero-LLM small-talk short-circuit ─────────────────────────────────────
    # When `_small_talk_reply` is set (curated greeting / thanks / how-are-you
    # / identity / etc. matched in server/small_talk.py), stream that reply
    # immediately and return. Persists the turn + increments usage so the
    # dashboard analytics stay accurate, but spends ZERO LLM tokens. Modelled
    # on the canned-answer path below.
    if _is_smalltalk_w and _small_talk_reply is not None:
        _st_msg_id = None
        if session_id and not is_test_mode:
            try:
                async with pool.acquire() as conn:
                    await conn.execute(
                        "INSERT INTO messages (session_id, role, content) VALUES ($1, 'user', $2)",
                        session_id, clean_question,
                    )
                    _row = await conn.fetchrow(
                        "INSERT INTO messages (session_id, role, content, response_time_ms)"
                        " VALUES ($1, 'assistant', $2, 0) RETURNING id",
                        session_id, _small_talk_reply,
                    )
                    await conn.execute(
                        "UPDATE chat_sessions SET updated_at = now() WHERE id = $1",
                        session_id,
                    )
                _st_msg_id = _row["id"] if _row else None
            except Exception:
                logger.exception(
                    "widget_stream: failed to persist small-talk turn for session %s",
                    session_id,
                )
        if not is_test_mode:
            try:
                async with pool.acquire() as conn:
                    await conn.execute(
                        "INSERT INTO queries"
                        " (project_id, question, answer, sources, response_time_ms, session_id, max_similarity)"
                        " VALUES ($1,$2,$3,$4::jsonb,$5,$6,$7)",
                        req.project_id, clean_question, _small_talk_reply, json.dumps([]),
                        0, session_id, None,
                    )
            except Exception:
                logger.exception("widget_stream: small-talk analytics insert failed")
            try:
                await increment_query_usage(pool, owner_id)
            except Exception:
                logger.exception("widget_stream: small-talk usage increment failed")

        logger.info(
            "widget_stream: SMALL_TALK match project=%s session=%s",
            req.project_id, session_id,
        )
        _session_id_local = session_id
        _msg_id_local = _st_msg_id

        async def _st_stream():
            if _session_id_local:
                yield "data: " + json.dumps({"type": "session_id", "content": str(_session_id_local)}) + "\n\n"
            yield "data: " + json.dumps({"type": "token", "content": _small_talk_reply}) + "\n\n"
            if _msg_id_local:
                yield "data: " + json.dumps({"type": "message_id", "content": str(_msg_id_local)}) + "\n\n"
            yield "data: " + json.dumps({
                "type": "done",
                "session_id": str(_session_id_local) if _session_id_local else None,
                "canned_source": "small_talk",
            }) + "\n\n"

        return StreamingResponse(
            _st_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    if bot_type != "agentic" and not _is_smalltalk_w:
        try:
            from server.canned_answers import (
                lookup_quick_question_answer,
                lookup_specific_answer,
            )
            _canned = await lookup_specific_answer(pool, req.project_id, clean_question)
            if _canned is None:
                _canned = lookup_quick_question_answer(cfg, clean_question)
        except Exception:
            logger.exception("widget_stream: canned-answer lookup failed")
            _canned = None

        if _canned is not None:
            _canned_answer: str = _canned["answer"]
            _canned_source: str = _canned.get("source", "canned")

            # Persist user + canned-assistant turn so the conversation log
            # is consistent with the LLM path. Skipped in test mode.
            _canned_msg_id = None
            if session_id and not is_test_mode:
                try:
                    async with pool.acquire() as conn:
                        await conn.execute(
                            "INSERT INTO messages (session_id, role, content) VALUES ($1, 'user', $2)",
                            session_id, clean_question,
                        )
                        _row = await conn.fetchrow(
                            "INSERT INTO messages (session_id, role, content, response_time_ms)"
                            " VALUES ($1, 'assistant', $2, 0) RETURNING id",
                            session_id, _canned_answer,
                        )
                        await conn.execute(
                            "UPDATE chat_sessions SET updated_at = now() WHERE id = $1",
                            session_id,
                        )
                    _canned_msg_id = _row["id"] if _row else None
                except Exception:
                    logger.exception(
                        "widget_stream: failed to persist canned messages for session %s",
                        session_id,
                    )

            # Analytics row — keeps the dashboard "queries" chart accurate.
            if not is_test_mode:
                try:
                    async with pool.acquire() as conn:
                        await conn.execute(
                            "INSERT INTO queries"
                            " (project_id, question, answer, sources, response_time_ms, session_id, max_similarity)"
                            " VALUES ($1,$2,$3,$4::jsonb,$5,$6,$7)",
                            req.project_id, clean_question, _canned_answer, json.dumps([]),
                            0, session_id, None,
                        )
                except Exception:
                    logger.exception("widget_stream: canned analytics insert failed")
                # Canned answers still consume one query — the operator pays
                # for the matching infra and wants visibility on which path
                # answered each turn.
                try:
                    await increment_query_usage(pool, owner_id)
                except Exception:
                    logger.exception("widget_stream: canned usage increment failed")

            logger.info(
                "widget_stream: CANNED match source=%s project=%s session=%s",
                _canned_source, req.project_id, session_id,
            )

            _session_id_local = session_id
            _msg_id_local = _canned_msg_id

            async def _canned_stream():
                if _session_id_local:
                    yield (
                        "data: "
                        + json.dumps({"type": "session_id", "content": str(_session_id_local)})
                        + "\n\n"
                    )
                yield (
                    "data: "
                    + json.dumps({"type": "token", "content": _canned_answer})
                    + "\n\n"
                )
                if _msg_id_local:
                    yield (
                        "data: "
                        + json.dumps({"type": "message_id", "content": str(_msg_id_local)})
                        + "\n\n"
                    )
                _done = {
                    "type": "done",
                    "session_id": str(_session_id_local) if _session_id_local else None,
                    "canned_source": _canned_source,
                }
                yield "data: " + json.dumps(_done) + "\n\n"

            return StreamingResponse(
                _canned_stream(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )

    # RAG retrieval (skipped entirely for agentic bots — the rag_search tool handles it)
    skip_retrieval = (bot_type == "agentic") or _is_conversational(clean_question)
    # ── History-aware query rewriting (follow-up detection) ─────────────────
    # For multi-turn conversations, follow-ups like "and the second one?"
    # have no standalone retrieval signal — resolve pronouns/implicit refs
    # against prior turns BEFORE embedding. Standalone questions skip the
    # rewrite entirely (zero LLM cost) thanks to the cheap pre-detector.
    retrieval_query: str = clean_question
    if not skip_retrieval and bot_type != "agentic" and history_messages:
        try:
            from server.query_rewrite import rewrite_for_retrieval
            retrieval_query = await rewrite_for_retrieval(clean_question, history_messages)
        except Exception:
            logger.exception("widget_stream: history rewrite failed; using raw question")
            retrieval_query = clean_question

    query_embedding = None
    if not skip_retrieval:
        try:
            vectors = await get_embeddings_batch([retrieval_query])
            query_embedding = vectors[0] if vectors else None
        except Exception:
            logger.exception("widget_stream: embedding failed project_id=%s", req.project_id)
            raise HTTPException(503, detail="AI service temporarily unavailable")

    # ── Semantic query cache lookup ────────────────────────────────────────────
    # If we have an embedding AND a prior answer to a semantically-similar
    # query is still fresh (TTL + KB-version checked inside lookup), stream
    # it back immediately. Bypasses retrieval, tier routing, LLM, AND critic
    # — the cached answer already passed all of those when it was stored.
    # Skipped for agentic bots (tool-mediated flows are turn-specific).
    if (
        query_embedding
        and not is_test_mode
        and bot_type != "agentic"
        and not _is_smalltalk_w
    ):
        try:
            from server import semantic_cache as _sc
            _hit = await _sc.lookup(
                project_id=req.project_id,
                query_embedding=query_embedding,
            )
        except Exception:
            logger.exception("widget_stream: semantic cache lookup failed")
            _hit = None
        if _hit is not None:
            logger.info(
                "widget_stream: semantic CACHE HIT project=%s sim=%.3f matched=%r",
                req.project_id, _hit.similarity, _hit.matched_question[:60],
            )
            # Bill the query, persist the turn, then stream the cached answer.
            _now = int((time.monotonic() - t0) * 1000)
            _cached_msg_id = None
            if session_id:
                try:
                    async with pool.acquire() as conn:
                        await conn.execute(
                            "INSERT INTO messages (session_id, role, content) VALUES ($1, 'user', $2)",
                            session_id, clean_question,
                        )
                        _row = await conn.fetchrow(
                            "INSERT INTO messages (session_id, role, content, sources, response_time_ms)"
                            " VALUES ($1, 'assistant', $2, $3::jsonb, $4) RETURNING id",
                            session_id, _hit.answer, json.dumps(_hit.sources), _now,
                        )
                        await conn.execute(
                            "UPDATE chat_sessions SET updated_at = now() WHERE id = $1", session_id,
                        )
                    _cached_msg_id = _row["id"] if _row else None
                except Exception:
                    logger.exception("widget_stream: cache-hit persist failed")
            try:
                async with pool.acquire() as conn:
                    await conn.execute(
                        "INSERT INTO queries (project_id, question, answer, sources, response_time_ms, session_id, max_similarity)"
                        " VALUES ($1,$2,$3,$4::jsonb,$5,$6,$7)",
                        req.project_id, clean_question, _hit.answer,
                        json.dumps(_hit.sources), _now, session_id, None,
                    )
            except Exception:
                logger.exception("widget_stream: cache-hit analytics failed")
            try:
                await increment_query_usage(pool, owner_id)
            except Exception:
                logger.exception("widget_stream: cache-hit usage increment failed")

            _sid_local = session_id
            _mid_local = _cached_msg_id
            _hit_local = _hit

            async def _cache_stream():
                if _sid_local:
                    yield "data: " + json.dumps({"type": "session_id", "content": str(_sid_local)}) + "\n\n"
                yield "data: " + json.dumps({"type": "token", "content": _hit_local.answer}) + "\n\n"
                if _mid_local:
                    yield "data: " + json.dumps({"type": "message_id", "content": str(_mid_local)}) + "\n\n"
                yield "data: " + json.dumps({
                    "type": "done",
                    "session_id": str(_sid_local) if _sid_local else None,
                    "rag_tier": 0,                       # 0 = served from semantic cache
                    "cache_hit": True,
                    "cache_similarity": round(_hit_local.similarity, 3),
                    "original_tier": _hit_local.original_tier,
                }) + "\n\n"

            return StreamingResponse(
                _cache_stream(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )

    chunks: list[str] = []
    sources: list[str] = []
    retrieval_max_sim: float | None = None
    if query_embedding:
        try:
            chunks, sources, retrieval_max_sim = await _retrieve_chunks_hybrid(
                pool,
                req.project_id,
                retrieval_query,  # rewritten query (or original if no rewrite needed)
                query_embedding,
                rag_profile["top_k"],
                settings.rag_similarity_threshold,
            )
        except Exception:
            pass

    # ── 3-tier RAG response router ─────────────────────────────────────────────
    # Confidence-driven dispatch to minimise LLM token spend. Skipped for
    # agentic bots (tool-mediated) and for fallback / small-talk turns.
    #
    #   Tier 1 (≥ 0.90 similarity)  → return top chunk verbatim, zero LLM tokens
    #   Tier 2 (≥ 0.70 similarity)  → mini-model + lean system prompt + tight max_tokens
    #   Tier 3 (else, default)      → existing flow with the project's configured model
    #
    # The thresholds + model live as module constants near _RERANK_TOP_N so
    # they're easy to retune without code edits to the hot path.
    chat_model_to_use: str = settings.chat_model
    max_tokens_for_response: int = max_tokens
    response_tier: int = 3

    # Tier 1 is verbatim chunk return — no LLM is called at all, so it
    # cannot possibly emit the [[HANDOFF]] sentinel. When handoff triggers
    # are active we must skip Tier 1 entirely; the same chunk gets handed
    # to Tier 2 where the LLM can decide whether to escalate.
    #
    # Tier 2 IS an LLM call, just with a slim prompt. To make handoff work
    # there we inject the same HANDOFF rule into the Tier 2 system prompt
    # below (see `_handoff_rule_for_tier2`). This keeps the cost
    # optimisation for normal queries while letting trigger-matching
    # turns escalate properly.
    #
    # Both behaviours are gated on (handoff_enabled AND triggers AND
    # plan-allows-handoff). For free / starter plans the plan-gating check
    # at line ~1996 above already zeroes out handoff_triggers, so this
    # block is a no-op for them — they get the original Tier 1/2 speed.
    _has_active_handoff = handoff_enabled and bool(handoff_triggers)
    if (
        bot_type != "agentic"
        and not _is_smalltalk_w
        and chunks
        and retrieval_max_sim is not None
    ):
        # Skip Tier 1 when handoff is active — verbatim path can't escalate.
        _tier1_eligible = (
            retrieval_max_sim >= TIER1_SIMILARITY_FLOOR
            and not _has_active_handoff
        )
        if _tier1_eligible:
            # Tier 1 — return the top chunk directly, no LLM. The chunk text
            # already starts at the matched user-story marker (NPT-aware
            # chunker), so we can stream it verbatim with light cleanup.
            top_chunk = chunks[0]

            # ── Tier 1 validation gate ─────────────────────────────────────
            # A 0.60+ similarity score is necessary but not sufficient:
            #   (a) very short chunks (<200 chars) don't answer questions
            #   (b) chunks with low question-word overlap matched on
            #       headers/footers, not on content
            # On failure we demote to Tier 2 — same chunk gets handed to
            # gpt-4o-mini which will synthesise an actual answer.
            from server.critic import _tokenize as _critic_tokenize
            q_tokens = _critic_tokenize(clean_question)
            c_tokens = _critic_tokenize(top_chunk)
            chunk_overlap = (
                len(q_tokens & c_tokens) / max(len(q_tokens), 1) if q_tokens else 0.0
            )
            t1_demoted_reason: Optional[str] = None
            if len(top_chunk) < TIER1_MIN_CHUNK_LENGTH_CHARS:
                t1_demoted_reason = f"chunk too short ({len(top_chunk)} < {TIER1_MIN_CHUNK_LENGTH_CHARS} chars)"
            elif q_tokens and chunk_overlap < TIER1_MIN_QUESTION_OVERLAP:
                t1_demoted_reason = (
                    f"low question-overlap ({chunk_overlap:.2f} < {TIER1_MIN_QUESTION_OVERLAP})"
                )

            if t1_demoted_reason:
                logger.info(
                    "widget_stream: TIER 1 demoted to TIER 2 project=%s reason=%s",
                    req.project_id, t1_demoted_reason,
                )
                # Fall through to Tier 2: the same top chunk gets handed
                # to gpt-4o-mini for proper synthesis. No early-return here.
                # Handoff prompt augmentation handled identically to the
                # direct Tier 2 path below.
                response_tier = 2
                chat_model_to_use = TIER2_MODEL
                max_tokens_for_response = min(max_tokens, TIER2_MAX_TOKENS)
                system_prompt = (
                    _tier2_prompt_with_handoff(handoff_triggers)
                    if _has_active_handoff
                    else TIER2_SYSTEM_PROMPT
                )
                # History retained (trimmed) so follow-ups resolve correctly.
            else:
                # ── Tier 1 validation passed — direct chunk return path ──
                answer_text = _clean_chunk_for_direct_return(top_chunk)
                elapsed_ms = int((time.monotonic() - t0) * 1000)

                # Persist user + assistant turn so transcript stays consistent.
                persisted_msg_id = None
                if session_id and not is_test_mode:
                    try:
                        async with pool.acquire() as conn:
                            await conn.execute(
                                "INSERT INTO messages (session_id, role, content) VALUES ($1, 'user', $2)",
                                session_id, clean_question,
                            )
                            _row = await conn.fetchrow(
                                "INSERT INTO messages (session_id, role, content, sources, response_time_ms)"
                                " VALUES ($1, 'assistant', $2, $3::jsonb, $4) RETURNING id",
                                session_id, answer_text, json.dumps(sources), elapsed_ms,
                            )
                            await conn.execute(
                                "UPDATE chat_sessions SET updated_at = now() WHERE id = $1", session_id,
                            )
                        persisted_msg_id = _row["id"] if _row else None
                    except Exception:
                        logger.exception("widget_stream: Tier1 persist failed for session %s", session_id)

                # Analytics + usage. Tier 1 still costs the operator 1 query
                # so they can track which questions short-circuit the LLM.
                if not is_test_mode:
                    try:
                        async with pool.acquire() as conn:
                            await conn.execute(
                                "INSERT INTO queries"
                                " (project_id, question, answer, sources, response_time_ms, session_id, max_similarity)"
                                " VALUES ($1,$2,$3,$4::jsonb,$5,$6,$7)",
                                req.project_id, clean_question, answer_text, json.dumps(sources),
                                elapsed_ms, session_id, float(retrieval_max_sim),
                            )
                    except Exception:
                        logger.exception("widget_stream: Tier1 analytics insert failed")
                    try:
                        await increment_query_usage(pool, owner_id)
                    except Exception:
                        logger.exception("widget_stream: Tier1 usage increment failed")

                logger.info(
                    "widget_stream: TIER 1 hit project=%s sim=%.3f chunk_len=%d",
                    req.project_id, retrieval_max_sim, len(top_chunk),
                )

                _session_id_local = session_id
                _msg_id_local = persisted_msg_id

                async def _tier1_stream():
                    if _session_id_local:
                        yield (
                            "data: "
                            + json.dumps({"type": "session_id", "content": str(_session_id_local)})
                            + "\n\n"
                        )
                    yield (
                        "data: "
                        + json.dumps({"type": "token", "content": answer_text})
                        + "\n\n"
                    )
                    if _msg_id_local:
                        yield (
                            "data: "
                            + json.dumps({"type": "message_id", "content": str(_msg_id_local)})
                            + "\n\n"
                        )
                    yield (
                        "data: "
                        + json.dumps({
                            "type": "done",
                            "session_id": str(_session_id_local) if _session_id_local else None,
                            "rag_tier": 1,
                            "max_similarity": round(float(retrieval_max_sim), 3),
                        })
                        + "\n\n"
                    )

                return StreamingResponse(
                    _tier1_stream(),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
                )

        elif retrieval_max_sim >= TIER2_SIMILARITY_FLOOR:
            # Tier 2 — cheap synthesis model + lean prompt + tight cap.
            # If handoff is active, fold the HANDOFF rule into the lean
            # prompt so the LLM can still emit the escalation sentinel.
            response_tier = 2
            chat_model_to_use = TIER2_MODEL
            max_tokens_for_response = min(max_tokens, TIER2_MAX_TOKENS)
            system_prompt = (
                _tier2_prompt_with_handoff(handoff_triggers)
                if _has_active_handoff
                else TIER2_SYSTEM_PROMPT
            )
            # Keep conversation history here too: dropping it broke follow-ups
            # ("explain them" → "explain what?"). It's already capped to ~5 pairs
            # and ~350 tokens by _trim_history_to_budget, so the overhead is
            # small and pronoun/reference resolution stays intact.
            logger.info(
                "widget_stream: TIER 2 hit project=%s sim=%.3f model=%s",
                req.project_id, retrieval_max_sim, chat_model_to_use,
            )

    # Build messages payload — cache-friendly: chunks in user message, not system.
    enable_actions = bool(cfg.get("enable_actions", False))
    use_fallback = cfg.get("strict_mode") and not chunks and not skip_retrieval
    if not use_fallback:
        if chunks:
            context_text = "\n\n".join(chunks)
            if len(context_text) > rag_profile["max_context_chars"]:
                context_text = context_text[:rag_profile["max_context_chars"]]
            # Inline identifier rewrite — see the matching logic in
            # server.channels.pipeline.process_query for the full rationale.
            # Short version: parenthetical "user means NPT-004" hints alone
            # failed under temperature > 0; rewriting the question itself
            # makes the substitution airtight.
            _q_for_llm, _subs = _normalize_identifiers_in_text(
                clean_question, context_text.lower()
            )
            if _subs:
                logger.debug("widget_stream: identifier rewrite %s", _subs)
            user_content = (
                "RELEVANT INFORMATION:\n"
                f"{context_text}\n\n"
                f"QUESTION: {_q_for_llm}"
            )
        else:
            user_content = clean_question
        messages_payload: list[dict] = [
            {"role": "system", "content": system_prompt},
            *history_messages,
            {"role": "user", "content": user_content},
        ]
    else:
        messages_payload = []

    temperature = _get_temperature(cfg)

    async def _gen():
        full_answer = ""
        src_json = json.dumps(sources)
        suggested_topics: list[str] = []
        action_taken: str | None = None
        # Handoff trigger detection runs only if the operator enabled it AND
        # supplied at least one trigger. Otherwise the filter is in pass-through
        # mode and adds zero overhead.
        handoff_filter = HandoffStreamFilter(
            enabled=bool(handoff_enabled and handoff_triggers),
        )

        try:
            if session_id:
                yield f"data: {json.dumps({'type': 'session_id', 'content': str(session_id)})}\n\n"

            if project_env == "development":
                # Send the prefix as a visible token but do NOT add it to full_answer
                # — we don't want "[DEV]" persisted to the messages table.
                yield f"data: {json.dumps({'type': 'token', 'content': '[DEV] '})}\n\n"

            _user_pii_detected = False  # populated by agentic path; False elsewhere
            _agentic_turn_id = None     # set on the agentic path for message correlation

            if bot_type == "agentic":
                # ── Agentic path: queue-bridge → run_agentic_turn ─────────────
                from server.channels.agentic_loop import run_agentic_turn, FinalAnswer as _FA

                _event_queue: asyncio.Queue = asyncio.Queue()
                _final_holder: list[_FA] = []

                async def _agentic_emit(event_type: str, data: dict) -> None:
                    # Token events are routed through the handoff filter so a
                    # `[[HANDOFF]]` sentinel from the LLM never reaches the
                    # client. Once triggered, all subsequent tokens are
                    # suppressed and the fallback substitution happens at the
                    # end of _gen(). Non-token events pass through untouched.
                    if event_type == "token" and handoff_filter.enabled:
                        forward = handoff_filter.process(data.get("content", ""))
                        if not forward:
                            return
                        data = {**data, "content": forward}
                    await _event_queue.put((event_type, data))

                async def _run_agentic() -> None:
                    try:
                        _result = await run_agentic_turn(
                            project_id=req.project_id,
                            conversation_id=session_id,
                            user_message=clean_question,
                            history=history_messages,
                            emit=_agentic_emit,
                            pool=pool,
                            system_prompt=system_prompt,
                            pending_turn_id=req.pending_turn_id,
                            approved=req.approved,
                            pii_mode=pii_mode,
                            model=agentic_model,
                            test_mode=is_test_mode,
                            strict_rules=bool(proj.get("strict_rules", True) if proj else True),
                        )
                        _final_holder.append(_result)
                    except Exception as _exc:
                        logger.exception("widget_stream: agentic loop error: %s", _exc)
                        _final_holder.append(_FA(text=fallback))
                    finally:
                        await _event_queue.put(None)  # sentinel

                _task = asyncio.create_task(_run_agentic())

                while True:
                    try:
                        # 2-second timeout lets us poll for client disconnect
                        # without blocking indefinitely if the agentic loop stalls.
                        _item = await asyncio.wait_for(
                            _event_queue.get(), timeout=2.0
                        )
                    except asyncio.TimeoutError:
                        if await request.is_disconnected():
                            # Client closed the tab — cancel the loop to stop
                            # burning OpenAI tokens on an abandoned session.
                            _task.cancel()
                            await asyncio.gather(_task, return_exceptions=True)
                            return
                        if _task.done():
                            break
                        continue
                    if _item is None:
                        break
                    _etype, _edata = _item
                    yield f"data: {json.dumps({'type': _etype, **_edata})}\n\n"

                await _task

                _fa = _final_holder[0] if _final_holder else _FA(text=fallback)
                full_answer = _fa.text
                _user_pii_detected = _fa.pii_detected
                _agentic_turn_id = getattr(_fa, "turn_id", None)

                # If the filter buffered the tail of the agentic stream below
                # the sentinel-length threshold, drain it now so the user sees
                # the full response.
                _tail = handoff_filter.flush()
                if _tail:
                    yield f"data: {json.dumps({'type': 'token', 'content': _tail})}\n\n"

                # Emit token/cost summary for test-mode runs
                if is_test_mode:
                    yield f"data: {json.dumps({'type': 'turn_summary', 'prompt_tokens': _fa.prompt_tokens, 'completion_tokens': _fa.completion_tokens, 'cached_tokens': _fa.cached_tokens, 'estimated_cost_usd': _fa.estimated_cost_usd})}\n\n"

                if _fa.is_pending and _fa.pending_turn_id:
                    yield f"data: {json.dumps({'type': 'pending', 'pending_turn_id': str(_fa.pending_turn_id)})}\n\n"
                    # Don't store messages for a pending (paused) turn
                    done_payload: dict = {
                        "type": "done",
                        "session_id": str(session_id) if session_id else None,
                        "pending": True,
                    }
                    yield f"data: {json.dumps(done_payload)}\n\n"
                    return

            elif use_fallback:
                full_answer = fallback
                yield f"data: {json.dumps({'type': 'token', 'content': fallback})}\n\n"
            elif enable_actions:
                # Step 1: non-streaming probe to detect tool use.
                all_tools = await get_tools_for_project(pool, req.project_id)
                resp1 = await async_openai.chat.completions.create(
                    model=chat_model_to_use,
                    messages=messages_payload,
                    max_tokens=max_tokens_for_response,
                    temperature=temperature,
                    tools=all_tools,
                    tool_choice="auto",
                )
                first_msg = resp1.choices[0].message
                tool_calls = first_msg.tool_calls or []

                # FAST PATH: no tool calls → reuse the probe content and SKIP the
                # second LLM call entirely. The old code re-invoked the model
                # with the identical prompt just to stream the tokens — doubling
                # cost for every widget query that didn't fire a tool (the
                # common case).
                if not tool_calls:
                    content = (first_msg.content or "").strip() or fallback
                    forward = handoff_filter.process(content)
                    if handoff_filter.triggered:
                        full_answer = forward or ""
                    else:
                        full_answer = forward
                        if forward:
                            yield f"data: {json.dumps({'type': 'token', 'content': forward})}\n\n"
                        # Flush the buffer in case the response was shorter than
                        # the sentinel-length threshold.
                        tail = handoff_filter.flush()
                        if tail:
                            full_answer += tail
                            yield f"data: {json.dumps({'type': 'token', 'content': tail})}\n\n"
                    # Skip the second streaming call below.
                    stream_resp = None
                else:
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
                            result = await execute_custom_action(pool, req.project_id, tc.function.name, args)
                        else:
                            result = await execute_tool(
                                tc.function.name, args, req.project_id, session_id, pool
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
                    final_messages = messages_payload + tool_result_msgs

                    # Step 2 (only when a tool fired): stream the final answer
                    # synthesised from the tool results.
                    stream_resp = await async_openai.chat.completions.create(
                        model=chat_model_to_use,
                        messages=final_messages,
                        max_tokens=max_tokens_for_response,
                        temperature=temperature,
                        stream=True,
                    )
                # Owner-facing disclaimer scrubber — drops "Heads up — please
                # double-check" sentences mid-stream so the end-user never sees
                # them. See DisclaimerStreamFilter.
                disclaimer_filter = DisclaimerStreamFilter()
                if stream_resp is not None:
                    _ix = 0
                    try:
                        async for chunk in stream_resp:
                            _ix += 1
                            if (_ix & 7) == 0:
                                try:
                                    if await request.is_disconnected():
                                        logger.info("widget stream: client disconnected; aborting OpenAI stream")
                                        break
                                except Exception:
                                    pass
                            if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                                token = chunk.choices[0].delta.content
                                forward = handoff_filter.process(token)
                                if handoff_filter.triggered:
                                    break  # stop reading the LLM stream entirely
                                if forward:
                                    forward = disclaimer_filter.process(forward)
                                    if forward:
                                        full_answer += forward
                                        yield f"data: {json.dumps({'type': 'token', 'content': forward})}\n\n"
                    finally:
                        try:
                            if hasattr(stream_resp, "aclose"):
                                await stream_resp.aclose()
                        except Exception:
                            logger.debug("widget stream: aclose failed", exc_info=True)
                    # Flush any buffered text the filter held onto (short responses
                    # that never reached the sentinel-length threshold).
                    tail = handoff_filter.flush()
                    if tail:
                        tail = disclaimer_filter.process(tail)
                    tail2 = disclaimer_filter.flush()
                    final_tail = (tail or "") + (tail2 or "")
                    if final_tail:
                        full_answer += final_tail
                        yield f"data: {json.dumps({'type': 'token', 'content': final_tail})}\n\n"

                if not full_answer and not handoff_filter.triggered:
                    full_answer = fallback
                    yield f"data: {json.dumps({'type': 'token', 'content': fallback})}\n\n"
            else:
                stream_resp = await async_openai.chat.completions.create(
                    model=chat_model_to_use,
                    messages=messages_payload,
                    max_tokens=max_tokens_for_response,
                    temperature=temperature,
                    stream=True,
                )
                disclaimer_filter = DisclaimerStreamFilter()
                _ix = 0
                try:
                    async for chunk in stream_resp:
                        _ix += 1
                        if (_ix & 7) == 0:
                            try:
                                if await request.is_disconnected():
                                    logger.info("widget stream (no-tools): client disconnected; aborting OpenAI stream")
                                    break
                            except Exception:
                                pass
                        if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                            token = chunk.choices[0].delta.content
                            forward = handoff_filter.process(token)
                            if handoff_filter.triggered:
                                break
                            if forward:
                                forward = disclaimer_filter.process(forward)
                                if forward:
                                    full_answer += forward
                                    yield f"data: {json.dumps({'type': 'token', 'content': forward})}\n\n"
                finally:
                    try:
                        if hasattr(stream_resp, "aclose"):
                            await stream_resp.aclose()
                    except Exception:
                        logger.debug("widget stream: aclose failed", exc_info=True)
                tail = handoff_filter.flush()
                if tail:
                    tail = disclaimer_filter.process(tail)
                tail2 = disclaimer_filter.flush()
                final_tail = (tail or "") + (tail2 or "")
                if final_tail:
                    full_answer += final_tail
                    yield f"data: {json.dumps({'type': 'token', 'content': final_tail})}\n\n"

                if not full_answer and not handoff_filter.triggered:
                    full_answer = fallback
                    yield f"data: {json.dumps({'type': 'token', 'content': fallback})}\n\n"

        except Exception:
            logger.exception("widget_stream: GPT stream error for project %s", req.project_id)
            yield f"data: {json.dumps({'type': 'error', 'content': 'Something went wrong. Please try again.'})}\n\n"
            return

        # ── Handoff finalization ─────────────────────────────────────────────
        # When the filter caught the [[HANDOFF]] sentinel, the user has seen
        # nothing yet. Emit the operator-configured fallback as a single token
        # so the message bubble fills in, then substitute it as the stored
        # answer. The inbox row is created later by /api/widget/handoff once
        # the user actually submits the email form — one trigger, one inbox
        # entry (the one with the email).
        if handoff_filter.triggered:
            fallback_text = (handoff_fallback or "").strip() or HANDOFF_DEFAULT_FALLBACK
            full_answer = fallback_text
            yield f"data: {json.dumps({'type': 'token', 'content': fallback_text})}\n\n"

        # ── Critic: groundedness + relevance guardrail (Tier 2 / Tier 3 only) ──
        # Smart triggering — only run when there's real risk of a bad answer:
        #   - Agentic bots have their own guardrails; skip.
        #   - Fallback answers don't need critiquing.
        #   - Handoff-triggered answers are operator-configured; skip.
        #   - High-confidence Tier 2 (max_sim ≥ 0.50) typically passes;
        #     skip the critic call to save tokens.
        #   - Tier 2 in the shakier band (0.40–0.49) and all Tier 3 → critique.
        #
        # The critic itself has cheap heuristic fast-paths (declined-phrase
        # detection, overlap scoring) that resolve PASS/FAIL without an LLM
        # call ~80% of the time. The LLM critic only fires in the genuinely
        # ambiguous middle band.
        _critic_verdict: Optional[str] = None
        _critic_reason: Optional[str] = None
        _should_critique = (
            bot_type != "agentic"
            and not use_fallback
            and not handoff_filter.triggered
            and full_answer
            and bool(chunks)
            and response_tier in (2, 3)
            and (
                response_tier == 3
                or (retrieval_max_sim is not None and retrieval_max_sim < 0.50)
            )
        )
        if _should_critique:
            try:
                from server.critic import critique as _critique
                _cr = await _critique(
                    question=clean_question,
                    answer=full_answer,
                    chunks=chunks,
                    max_similarity=retrieval_max_sim,
                )
                _critic_verdict = _cr.verdict
                _critic_reason = _cr.reason
                logger.info(
                    "widget_stream: critic project=%s tier=%s verdict=%s used_llm=%s reason=%r",
                    req.project_id, response_tier, _cr.verdict, _cr.used_llm, _cr.reason,
                )
                if _cr.verdict == "FAIL":
                    # Critic flagged the answer as poorly grounded. The
                    # verdict still flows through to the operator: it's
                    # logged above (line 3044), it gates the response
                    # cache below (line 3079), and `_critic_verdict` is
                    # surfaced in dashboard analytics. We deliberately do
                    # NOT append a user-facing caveat — end-users are
                    # paying customers of the business, not the business
                    # owner, and confidence disclaimers in chat erode trust
                    # in the bot. The Knowledge Gaps page is where this
                    # signal belongs.
                    pass
            except Exception:
                logger.exception("widget_stream: critic call failed; not blocking answer")

        elapsed_ms = int((time.monotonic() - t0) * 1000)

        # ── Semantic query cache STORE ─────────────────────────────────────────
        # Only cache when ALL of:
        #   - We have an embedding (no embedding = nothing to key on)
        #   - The answer isn't the operator's fallback or a handoff message
        #   - The critic didn't FAIL (don't cache unverified answers)
        #   - The bot isn't agentic (turn-specific tool flows)
        #   - Test mode is off
        # This is the "cache only after all quality checks complete" guarantee.
        if (
            not is_test_mode
            and bot_type != "agentic"
            and query_embedding
            and full_answer
            and full_answer != fallback
            and not handoff_filter.triggered
            and not use_fallback
            and _critic_verdict != "FAIL"
        ):
            try:
                from server import semantic_cache as _sc
                await _sc.store(
                    project_id=req.project_id,
                    question=clean_question,
                    query_embedding=query_embedding,
                    answer=full_answer,
                    sources=sources,
                    rag_tier=response_tier,
                    max_similarity=retrieval_max_sim,
                )
            except Exception:
                logger.exception("widget_stream: semantic cache store failed")

        # Store messages (skipped entirely in test mode — no session exists)
        # For agentic resumption turns, skip the user message insert (already stored originally).
        # Strip owner-facing disclaimers from the persisted answer so the
        # conversation history (analytics, audit trail, re-render on
        # refresh) is clean. The stream itself can't be retroactively
        # edited — the prompt's "never warn the end user" rule is the
        # primary defence for the live stream.
        try:
            from server.channels.pipeline import _strip_user_facing_disclaimers
            full_answer = _strip_user_facing_disclaimers(full_answer)
        except Exception:
            logger.exception("widget_stream: disclaimer strip failed")

        _store_user_msg = bool(clean_question) and not is_test_mode
        msg_id = None
        if session_id and not is_test_mode:
            try:
                async with pool.acquire() as conn:
                    if _store_user_msg:
                        await conn.execute(
                            "INSERT INTO messages (session_id, role, content, pii_detected, turn_id)"
                            " VALUES ($1, 'user', $2, $3, $4)",
                            session_id, clean_question, _user_pii_detected, _agentic_turn_id,
                        )
                    row = await conn.fetchrow(
                        "INSERT INTO messages"
                        " (session_id, role, content, sources, response_time_ms, turn_id)"
                        " VALUES ($1, 'assistant', $2, $3::jsonb, $4, $5) RETURNING id",
                        session_id, full_answer, src_json, elapsed_ms, _agentic_turn_id,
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
        # Surface which RAG tier handled this turn so operators can audit
        # token-efficiency from the response payload.
        done_payload["rag_tier"] = response_tier
        if retrieval_max_sim is not None:
            done_payload["max_similarity"] = round(float(retrieval_max_sim), 3)
        if _critic_verdict is not None:
            done_payload["critic_verdict"] = _critic_verdict
            if _critic_reason:
                done_payload["critic_reason"] = _critic_reason
        if retrieval_query != clean_question:
            # Signal that the embedded query was rewritten from the raw user
            # input (typically a multi-turn follow-up resolution).
            done_payload["retrieval_query"] = retrieval_query
        if low_confidence:
            done_payload["low_confidence"] = True
        if suggested_topics:
            done_payload["suggested_topics"] = suggested_topics
        if action_taken:
            done_payload["action_taken"] = action_taken
        if handoff_filter.triggered:
            # Tells the widget to invoke the handoff UI flow after the answer
            # renders. The widget already has showHandoffPrompt() — it just
            # needed a server-pushed signal that isn't tied to RAG similarity.
            done_payload["handoff"] = True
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

        if project_env != "development" and not is_test_mode:
            await increment_query_usage(pool, owner_id)

        # ── Fire webhooks (best-effort, inside generator) ─────────────────────
        _sim = float(max_sim_val or 0.0)
        _wh_payload = {
            "question": clean_question, "answer": full_answer,
            "sources": sources, "session_id": str(session_id) if session_id else None,
            "confidence": round(_sim, 3),
        }
        try:
            await fire_webhooks_for_trigger(
                pool, req.project_id, "on_keyword", _wh_payload, {"question": clean_question}
            )
            if low_confidence:
                await fire_webhooks_for_trigger(
                    pool, req.project_id, "on_low_confidence", _wh_payload, {"confidence": _sim}
                )
        except Exception:
            logger.exception("widget_stream: webhook fire failed")

    # Concurrency guard: one active turn per session to prevent double-billing
    # and race conditions on message inserts.
    _session_key = str(session_id) if session_id else None
    if _session_key:
        if _session_key in _active_sessions:
            raise HTTPException(
                409,
                detail="A previous message is still being processed. Please wait a moment before sending another.",
            )
        _active_sessions.add(_session_key)

    async def _gen_with_cleanup():
        try:
            async for chunk in _gen():
                yield chunk
        finally:
            if _session_key:
                _active_sessions.discard(_session_key)

    return StreamingResponse(
        _gen_with_cleanup(),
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
async def widget_handoff(req: HandoffIn, request: Request) -> dict:
    """
    Widget calls this when a user opts into human support (low_confidence flow).
    Inserts a row into handoff_requests; returns confirmation.

    Cross-origin gate: matches widget_query / widget_query_stream — the
    requesting Origin/Referer must be in the project's allowed_origins
    list, or the request is rejected with 403. Without this gate, any
    third-party site could fire POSTs at a project's handoff endpoint and
    pollute the owner's inbox with arbitrary email + message rows.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Service unavailable")

    # Defence in depth — the widget UI already refuses to render the prompt
    # when handoff_available is False (see widget.js showHandoffPrompt). But
    # the endpoint must independently enforce the same three conditions so a
    # direct POST (curl, replayed request, old cached widget bundle) can't
    # bypass the UI gate and create handoff_requests rows for projects that
    # haven't earned them.
    async with pool.acquire() as conn:
        owner_row = await conn.fetchrow(
            """SELECT p.user_id, p.name AS project_name, u.email AS owner_email,
                      p.handoff_enabled, p.handoff_triggers, p.allowed_origins
               FROM projects p
               LEFT JOIN users u ON u.id = p.user_id
               WHERE p.id = $1""",
            req.project_id,
        )
    if not owner_row or not owner_row["user_id"]:
        # Don't leak project-existence; same 404 shape as widget_config.
        raise HTTPException(404, detail="Project not found")

    # 0. Origin gate — mirrors widget_query (lines 1520-1532). Empty list
    #    means "allow anywhere" for back-compat; any non-empty list is a
    #    strict allowlist matched by suffix (e.g. mybusiness.com matches
    #    shop.mybusiness.com).
    _origins = list(owner_row["allowed_origins"] or [])
    if _origins:
        _origin_hdr = (
            request.headers.get("origin")
            or request.headers.get("referer")
            or ""
        )
        _host = ""
        if _origin_hdr:
            try:
                from urllib.parse import urlparse
                _p = urlparse(_origin_hdr)
                _host = (_p.hostname or "").lower() + (f":{_p.port}" if _p.port else "")
            except Exception:
                _host = ""
        if not _host or not _origin_allowed(_host, _origins):
            logger.warning(
                "widget_handoff: origin %r blocked by allowlist for project %s",
                _host, req.project_id,
            )
            raise HTTPException(
                403,
                detail="This widget is not authorized for the current domain.",
            )

    # 1. Plan must allow handoff (free / trial plans → 402).
    await check_feature_access(pool, owner_row["user_id"], "handoff")

    # 2. Operator toggle must be ON. Defaults to FALSE in schema, so this
    #    rejects any project where the owner never explicitly enabled it.
    if not bool(owner_row["handoff_enabled"]):
        raise HTTPException(403, detail="Handoff is not enabled for this bot.")

    # 3. At least one trigger must be configured. Empty triggers with toggle
    #    on is a no-op state (the prompt builder also skips its block), so
    #    rejecting here keeps the inbox from filling with orphan rows.
    _raw_t = owner_row["handoff_triggers"]
    if isinstance(_raw_t, str):
        try:
            _raw_t = json.loads(_raw_t)
        except json.JSONDecodeError:
            _raw_t = []
    if not [t for t in (_raw_t or []) if str(t).strip()]:
        raise HTTPException(403, detail="Handoff has no triggers configured.")

    # Insert with a single retry: Neon's pooler can hand us a stale connection
    # after a compute auto-suspend, and the first INSERT hits ConnectionReset/
    # AbortedError. The pool replaces dead connections on the next acquire(),
    # so one retry covers this without masking real failures.
    _insert_params = (
        req.project_id,
        req.session_id,
        (req.email or "").strip() or None,
        (req.message or "").strip()[:2000],
    )
    _last_exc: Exception | None = None
    for _attempt in range(2):
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    """INSERT INTO handoff_requests (project_id, session_id, user_email, user_message)
                       VALUES ($1, $2, $3, $4)""",
                    *_insert_params,
                )
            _last_exc = None
            break
        except (OSError,
                asyncpg.exceptions.PostgresConnectionError,
                asyncpg.exceptions.InterfaceError) as exc:
            logger.warning(
                "widget_handoff: transient DB error on attempt %d for project %s: %s",
                _attempt + 1, req.project_id, exc,
            )
            _last_exc = exc
            continue
        except Exception as exc:
            _last_exc = exc
            break
    if _last_exc is not None:
        logger.exception(
            "widget_handoff: failed to insert handoff_request for project %s",
            req.project_id,
            exc_info=_last_exc,
        )
        raise HTTPException(500, detail="Failed to submit handoff request")

    # Notify the project owner (fire-and-forget)
    try:
        if owner_row and owner_row["owner_email"]:
            import asyncio as _asyncio
            from server.config import get_settings as _get_settings
            from server.email import render_handoff_notification, send_email
            base_url = (_get_settings().base_url or "").rstrip("/")
            user_msg = (req.message or "").strip()[:400]
            subject, html = render_handoff_notification(
                owner_row["project_name"] or "your project",
                user_msg,
                f"{base_url}/dashboard",
            )
            _asyncio.create_task(send_email(owner_row["owner_email"], subject, html))
    except Exception:
        logger.warning("widget_handoff: failed to schedule notification email", exc_info=True)

    # In-dashboard notification for the project owner.
    try:
        if owner_row and owner_row["user_id"]:
            from server.notifications import create_notification
            user_msg_preview = (req.message or "").strip()[:120]
            await create_notification(
                pool,
                user_id=owner_row["user_id"],
                project_id=req.project_id,
                category="handoff",
                severity="warning",
                title="Handoff requested",
                description=(
                    f"A visitor on {owner_row['project_name'] or 'your project'} "
                    f"asked for a human" + (f': "{user_msg_preview}"' if user_msg_preview else ".")
                ),
                link="/app/handoffs",
                metadata={
                    "session_id": str(req.session_id) if req.session_id else None,
                    "user_email": (req.email or "").strip() or None,
                },
            )
    except Exception:
        logger.exception("widget_handoff: dashboard notification failed")

    # Fire on_handoff webhook + on_conversation_end (handoff effectively ends the
    # bot conversation). Best-effort, fire-and-forget — failures are logged.
    try:
        import asyncio as _asyncio_ho
        _wh_payload = {
            "project_id": str(req.project_id),
            "session_id": str(req.session_id) if req.session_id else None,
            "user_email": (req.email or "").strip() or None,
            "user_message": (req.message or "").strip()[:2000],
        }
        _asyncio_ho.create_task(fire_webhooks_for_trigger(
            pool, req.project_id, "on_handoff", _wh_payload,
        ))
        _asyncio_ho.create_task(fire_webhooks_for_trigger(
            pool, req.project_id, "on_conversation_end",
            {**_wh_payload, "ended_via": "handoff"},
        ))
    except Exception:
        logger.exception("widget_handoff: webhook fire failed for project %s", req.project_id)

    return {"ok": True}
