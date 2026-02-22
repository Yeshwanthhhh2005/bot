"""
Database connection pool and lifecycle.
Uses asyncpg with pgvector for Neon Postgres.
Phase 7: optional HNSW index on chunks.embedding for fast similarity search.
"""
from __future__ import annotations

import logging

import asyncpg
from pgvector.asyncpg import register_vector

from server.config import get_settings

logger = logging.getLogger(__name__)

# Global pool; set during lifespan, used by routes
_pool: asyncpg.Pool | None = None


async def get_pool() -> asyncpg.Pool:
    """Return the application connection pool. Raises if not initialized."""
    if _pool is None:
        raise RuntimeError("Database pool not initialized")
    return _pool


async def _init_connection(conn: asyncpg.Connection) -> None:
    """Register pgvector type on each new pool connection."""
    await register_vector(conn)


async def init_db() -> asyncpg.Pool:
    """
    Create connection pool and run schema migrations.
    Call once at startup (e.g. in FastAPI lifespan).
    """
    global _pool
    settings = get_settings()
    _pool = await asyncpg.create_pool(
        settings.database_url,
        min_size=1,
        max_size=10,
        command_timeout=60,
        init=_init_connection,
    )
    async with _pool.acquire() as conn:
        await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        await _run_schema(conn)
        await _ensure_hnsw_index(conn)
    return _pool


async def _ensure_hnsw_index(conn: asyncpg.Connection) -> None:
    """Phase 7: Create HNSW index on chunks.embedding if supported (pgvector 0.5+)."""
    try:
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_l2_ops)"
        )
        logger.info("HNSW index on chunks.embedding created or already exists")
    except Exception as e:
        logger.warning("HNSW index not created (pgvector 0.5+ required): %s", e)


async def _run_schema(conn: asyncpg.Connection) -> None:
    """Execute schema SQL to create tables if they do not exist. Runs one statement at a time."""
    from pathlib import Path

    schema_path = Path(__file__).resolve().parent / "schema.sql"
    if not schema_path.exists():
        return
    sql = schema_path.read_text(encoding="utf-8")
    # Strip comments and split by semicolon; execute each non-empty statement
    statements = [
        s.strip()
        for s in sql.split(";")
        if s.strip() and not s.strip().startswith("--")
    ]
    for stmt in statements:
        if stmt:
            await conn.execute(stmt)


async def close_db() -> None:
    """Close the connection pool. Call once at shutdown."""
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


async def check_db() -> bool:
    """
    Verify database connectivity (e.g. for health checks).
    Returns True if a simple query succeeds.
    """
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.fetchval("SELECT 1")
        return True
    except Exception:
        return False
