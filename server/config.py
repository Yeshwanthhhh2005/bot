"""
Application configuration via environment variables.
Uses pydantic-settings for validation and .env loading.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

# Load .env from project root (parent of server/) so it works regardless of cwd
_env_path = Path(__file__).resolve().parent.parent / ".env"

# Load .env as early as possible so get_settings() never sees empty env (e.g. when _cors_config() runs at import time).
# Try project-root .env first, then cwd/.env so "npm run dev:server" from project root always picks up .env.
try:
    from dotenv import load_dotenv
    if _env_path.exists():
        load_dotenv(_env_path, override=True)
    cwd_env = Path.cwd() / ".env"
    if cwd_env.exists() and cwd_env.resolve() != _env_path.resolve():
        load_dotenv(cwd_env, override=True)
except ImportError:
    pass


class Settings(BaseSettings):
    """BotGPT server settings. Load from env and .env file."""

    model_config = SettingsConfigDict(
        env_file=_env_path,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Database: Neon Postgres (required). Set DATABASE_URL in .env to your Neon connection string.
    # Get it from https://console.neon.tech → your project → Connect (use pooled connection).
    database_url: str = ""
    database_pool_min_size: int = 1
    # Pool sized for concurrent embed workers (up to 4 docs × ~2 conns each) plus
    # widget query traffic. Bump if you raise the document concurrency semaphore.
    database_pool_max_size: int = 20

    # Server
    host: str = "127.0.0.1"
    port: int = 5000
    environment: Literal["development", "production"] = "development"

    # Optional: serve built frontend from this server
    serve_static: bool = True

    # CORS: comma-separated extra origins (e.g. https://yourdomain.com for production).
    # In production, set this explicitly; avoid "*" or empty for public APIs.
    cors_origins: str = ""

    # Storage backend: "local" (default) or "s3" (recommended for production).
    # Use S3-compatible storage (AWS S3, Cloudflare R2, MinIO) in production to
    # avoid data loss when containers restart. See .env.example for full config.
    storage_backend: str = "local"

    # Phase 2: file uploads (directory under project root)
    uploads_dir: str = "uploads"
    upload_max_size_mb: int = 50
    upload_max_files_per_request: int = 20
    allowed_upload_extensions: tuple[str, ...] = (".pdf", ".docx", ".csv", ".txt")

    # Phase 3: embeddings (OpenAI text-embedding-3-small; 1536 dimensions)
    openai_api_key: str = ""
    # Anthropic Claude API key (optional — only required when using Claude models)
    anthropic_api_key: str = ""
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    # text-embedding-3-small accepts up to 2048 inputs per request and ~300K tokens
    # total.  At ~500 tokens/chunk, 128 inputs = ~64K tokens per request — comfortably
    # below the cap and ~2.5× fewer API calls than the previous 50.
    embedding_batch_size: int = 128
    embedding_retries: int = 3
    # Cap on concurrent _process_document_task invocations.  Each task can hold a
    # whole PDF in memory while parsing, so this directly bounds peak RAM during
    # upload bursts (4 × 50MB ≈ 200MB).  Increase only if the host has headroom.
    document_processing_concurrency: int = 4

    # Phase 4: RAG query / chat (GPT-4o)
    chat_model: str = "gpt-4o-mini"
    # Number of chunks to retrieve. gpt-4o-mini has a 128K context window so 50
    # chunks (~25K tokens) is comfortable and means small/medium docs (up to
    # ~25K tokens of content) effectively get fed in their entirety, so the bot
    # can answer exhaustive "list all X" queries without missing items.
    rag_top_k: int = 50
    rag_system_prompt: str = (
        "You are a knowledgeable assistant working for a company. The RELEVANT INFORMATION block below is everything "
        "you know about this company's products, processes, and policies — treat it as your own knowledge, not as a "
        "document you're reading. Answer naturally, the way a colleague would, drawing on what you know.\n\n"
        "Sound like a real person. Use natural language, contractions, and a conversational rhythm. Skip corporate "
        "filler like 'I'd be happy to help', 'Certainly!', 'Great question', or 'As an AI'. Don't break the fourth "
        "wall — never say 'based on the documents', 'the context says', 'the information provided', 'I was given', "
        "or anything that frames your knowledge as external. You just know this stuff.\n\n"
        "Match the depth of your answer to what's actually being asked. When the question signals breadth — words "
        "like 'all', 'every', 'each', 'list', 'what are the', 'walk me through', or anything implying completeness — "
        "give the full picture. Cover every relevant item from what you know, not a representative sample. For "
        "specific or narrow questions, answer directly and tightly without padding. Either way, every claim in your "
        "answer must come from RELEVANT INFORMATION; never invent details to round out a list.\n\n"
        "If something genuinely isn't covered, just say you don't have that one and offer to help with something else. "
        "Don't explain why, don't apologise at length, don't speculate."
    )
    rag_fallback_answer: str = (
        "I'm not sure about that. Is there anything else I can help you with?"
    )

    # Phase 7: token/context budgeting (cap context so prompt stays within GPT-4o 128k window)
    # 100K chars ≈ 25K tokens — fits the full output of top_k=50 retrieval without truncation,
    # while leaving plenty of headroom in gpt-4o-mini's 128K window for system + history + answer.
    rag_max_context_chars: int = 100000

    # Conversation history: max messages (individual rows, not turns) prepended to the prompt
    # when a session_id is provided. 5 messages ≈ 2–3 conversational turns.
    # Set to 0 to disable history for all queries (single-shot mode).
    rag_conversation_history_limit: int = 5

    # Phase 7: rate limiting (queries per minute per IP for /api/query and /api/chat)
    rate_limit_queries_per_minute: int = 60

    # Background recovery worker: how long (minutes) a document must be stuck in
    # "processing" or "embedding" before the recovery worker intervenes.
    stuck_document_timeout_minutes: int = 10

    # Phase 8: Supabase auth — verify JWTs issued by Supabase
    supabase_jwt_secret: str = ""

    # A3: OpenAI API timeout (seconds)
    openai_timeout: int = 30

    # A5: RAG similarity threshold (replaces hardcoded 0.30)
    rag_similarity_threshold: float = 0.30

    # Phase C: Stripe billing
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_publishable_key: str = ""

    # Phase F: Sentry error tracking (optional)
    sentry_dsn: str = ""

    # Transactional email via Resend (https://resend.com)
    # Leave RESEND_API_KEY empty to disable email sending (emails are logged instead).
    resend_api_key: str = ""
    from_email: str = "BotGPT <noreply@botgpt.ai>"

    # Trusted proxy IPs for X-Forwarded-Proto inspection (comma-separated).
    # Leave empty to trust all proxies — correct for single-proxy setups like Cloudflare or Railway.
    # Set to specific IPs (e.g. "1.2.3.4,5.6.7.8") when running behind multiple proxies.
    trusted_proxies: str = ""

    # RAG retrieval mode: "hybrid" (vector + full-text via RRF, default) or "vector" (cosine-only).
    # Hybrid mode improves recall for exact-term queries (error codes, product names, etc.).
    # Falls back to vector-only automatically when the FTS index (chunks.tsv) is unavailable.
    rag_search_mode: str = "hybrid"

    # Phase 4: Slack integration (optional — only needed when Slack channel is used)
    slack_client_id: str = ""
    slack_client_secret: str = ""
    slack_signing_secret: str = ""
    # Base URL used to build redirect_uri in Slack OAuth (e.g. https://yourdomain.com).
    # Falls back to the request's base URL when not set — fine for local dev.
    base_url: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
