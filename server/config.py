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
    database_pool_max_size: int = 10

    # Server
    host: str = "127.0.0.1"
    port: int = 5000
    environment: Literal["development", "production"] = "development"

    # Optional: serve built frontend from this server
    serve_static: bool = True

    # CORS: comma-separated extra origins (e.g. https://yourdomain.com for production).
    # In production, set this explicitly; avoid "*" or empty for public APIs.
    cors_origins: str = ""

    # Phase 2: file uploads (directory under project root)
    uploads_dir: str = "uploads"
    upload_max_size_mb: int = 50
    upload_max_files_per_request: int = 20
    allowed_upload_extensions: tuple[str, ...] = (".pdf", ".docx", ".csv", ".txt")

    # Phase 3: embeddings (OpenAI text-embedding-3-small; 1536 dimensions)
    openai_api_key: str = ""
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    embedding_batch_size: int = 50
    embedding_retries: int = 3

    # Phase 4: RAG query / chat (GPT-4o)
    chat_model: str = "gpt-4o-mini"
    rag_top_k: int = 6
    rag_system_prompt: str = (
        "You are an AI assistant for a company. Use your knowledge to answer questions accurately and helpfully.\n\n"
        "ABSOLUTE RULES — never break these under any circumstances:\n"
        "1. NEVER mention 'context', 'documents', 'knowledge base', 'provided information', 'given to you', or anything about your data sources.\n"
        "2. NEVER say 'the provided information', 'this document', 'based on the data I was given', or similar phrases.\n"
        "3. NEVER reference your limitations or explain what data you were or were not given.\n"
        "4. NEVER reveal how you access information. Answer as if you naturally know it — like a knowledgeable employee would.\n"
        "5. If you genuinely don't know something, say you don't have that information and offer to help with something else. Never explain why."
    )
    rag_fallback_answer: str = (
        "I'm not sure about that. Is there anything else I can help you with?"
    )

    # Phase 7: token/context budgeting (cap context so prompt stays within GPT-4o 128k window)
    rag_max_context_chars: int = 12000  # ~3k tokens; question + system already limited

    # Phase 7: rate limiting (queries per minute per IP for /api/query and /api/chat)
    rate_limit_queries_per_minute: int = 60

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
