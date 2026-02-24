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

# Ensure .env is loaded before Settings() reads it (e.g. when uvicorn --reload runs from another cwd)
try:
    from dotenv import load_dotenv
    if _env_path.exists():
        load_dotenv(_env_path, override=False)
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
    chat_model: str = "gpt-4o"
    rag_top_k: int = 5
    rag_system_prompt: str = (
        "You are a helpful assistant. Answer the user's question using ONLY the following context from company documents. "
        "If the context does not contain relevant information, say so clearly. Do not make up information. "
        "Keep answers concise and accurate."
    )
    rag_fallback_answer: str = (
        "I don't have enough information in the knowledge base to answer that. "
        "Please try rephrasing or ask something covered in the uploaded documents."
    )

    # Phase 7: token/context budgeting (cap context so prompt stays within GPT-4o 128k window)
    rag_max_context_chars: int = 12000  # ~3k tokens; question + system already limited

    # Phase 7: rate limiting (queries per minute per IP for /api/query and /api/chat)
    rate_limit_queries_per_minute: int = 60


@lru_cache
def get_settings() -> Settings:
    return Settings()
