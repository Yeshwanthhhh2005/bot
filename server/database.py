"""
Database connection pool and lifecycle.
Uses asyncpg with pgvector for Neon Postgres (or any Postgres with pgvector).
Neon: use pooled connection string from dashboard; SSL is enabled automatically.
Phase 7: optional HNSW index on chunks.embedding for fast similarity search.
"""
from __future__ import annotations

import asyncio
import logging
import ssl

import asyncpg
from pgvector.asyncpg import register_vector

from server.config import get_settings

logger = logging.getLogger(__name__)

# Global pool; set during lifespan, used by routes
_pool: asyncpg.Pool | None = None

# Neon can be slow on first connect; allow 45s and retry up to 3 times
CONNECT_TIMEOUT = 45
INIT_DB_RETRIES = 3
INIT_DB_RETRY_DELAY = 5


def _is_neon_or_ssl_required(database_url: str) -> bool:
    """True if URL is Neon or explicitly requires SSL (Neon requires SSL)."""
    url_lower = (database_url or "").lower()
    return "neon.tech" in url_lower or "sslmode=require" in url_lower


async def get_pool() -> asyncpg.Pool:
    """Return the application connection pool. Raises if not initialized."""
    if _pool is None:
        raise RuntimeError("Database pool not initialized")
    return _pool


async def _init_connection(conn: asyncpg.Connection) -> None:
    """Register pgvector type on each new pool connection."""
    await register_vector(conn)


async def init_db() -> asyncpg.Pool | None:
    """
    Create connection pool and run schema migrations.
    Call once at startup (e.g. in FastAPI lifespan).
    Neon: use DATABASE_URL from Neon Console (pooled connection recommended); SSL enabled automatically.
    """
    global _pool
    settings = get_settings()
    database_url = (settings.database_url or "").strip()
    if not database_url:
        logger.warning(
            "DATABASE_URL is not set. Set it in .env (project root) to your Neon connection string (https://console.neon.tech)."
        )
        return None  # App will run but DB routes return 503
    # Log that we're attempting connection (mask URL for security)
    try:
        from urllib.parse import urlparse
        p = urlparse(database_url)
        logger.info("Connecting to database at %s (Neon/Postgres)", p.hostname or "?")
    except Exception:
        pass

    min_size = getattr(settings, "database_pool_min_size", 1) or 1
    max_size = getattr(settings, "database_pool_max_size", 10) or 10

    # Neon (and any sslmode=require) requires SSL; asyncpg needs explicit ssl for some hosts
    ssl_ctx = None
    if _is_neon_or_ssl_required(database_url):
        ssl_ctx = ssl.create_default_context()
        logger.info("Database SSL enabled (Neon or sslmode=require)")

    last_error: Exception | None = None
    for attempt in range(1, INIT_DB_RETRIES + 1):
        try:
            if attempt > 1:
                logger.info("Database connection attempt %s/%s...", attempt, INIT_DB_RETRIES)
                await asyncio.sleep(INIT_DB_RETRY_DELAY)
            # Create extension before pool so that pool init (register_vector) can see the vector type
            conn_one = await asyncpg.connect(database_url, ssl=ssl_ctx, timeout=CONNECT_TIMEOUT)
            try:
                await conn_one.execute("CREATE EXTENSION IF NOT EXISTS vector")
            finally:
                await conn_one.close()

            pool = await asyncpg.create_pool(
                database_url,
                min_size=min_size,
                max_size=max_size,
                command_timeout=60,
                init=_init_connection,
                ssl=ssl_ctx,
                timeout=CONNECT_TIMEOUT,
            )
            try:
                async with (await pool.acquire()) as conn:
                    await _run_schema(conn)
                    await _ensure_hnsw_index(conn)
            except Exception as e:
                await pool.close()
                logger.exception("Schema or index setup failed: %s", e)
                raise
            _pool = pool
            logger.info("Database pool ready (Neon Postgres + pgvector)")
            return _pool
        except asyncio.TimeoutError as e:
            last_error = e
            logger.warning("Database connection attempt %s timed out after %ss: %s", attempt, CONNECT_TIMEOUT, e)
        except Exception as e:
            last_error = e
            logger.warning("Database connection attempt %s failed: %s %s", attempt, type(e).__name__, e)

    if last_error is not None:
        logger.exception("Database init failed after %s attempts. Last error: %s", INIT_DB_RETRIES, last_error)
        raise last_error
    return None


async def _ensure_hnsw_index(conn: asyncpg.Connection) -> None:
    """Phase 7: Create HNSW index on chunks.embedding if supported (pgvector 0.5+)."""
    try:
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_l2_ops)"
        )
        logger.info("HNSW index on chunks.embedding created or already exists")
    except Exception as e:
        logger.warning("HNSW index not created (pgvector 0.5+ required): %s", e)


def _split_sql_statements(sql: str) -> list[str]:
    """
    Split SQL into statements, respecting $$ ... $$ blocks (DO $$ ... $$ stays one statement).
    Neon and standard Postgres; avoids breaking DO blocks that contain semicolons.
    """
    statements: list[str] = []
    current: list[str] = []
    i = 0
    in_dollar = False
    n = len(sql)
    while i < n:
        if not in_dollar:
            if i < n - 1 and sql[i : i + 2] == "$$":
                in_dollar = True
                current.append("$$")
                i += 2
                continue
            if sql[i] == ";":
                stmt = "".join(current).strip()
                if stmt and not stmt.startswith("--"):
                    statements.append(stmt)
                current = []
                i += 1
                continue
            if sql[i] == "-" and i < n - 1 and sql[i + 1] == "-":
                while i < n and sql[i] != "\n":
                    i += 1
                continue
        else:
            end = sql.find("$$", i)
            if end == -1:
                current.append(sql[i:])
                break
            current.append(sql[i : end + 2])
            i = end + 2
            in_dollar = False
            continue
        current.append(sql[i])
        i += 1
    stmt = "".join(current).strip()
    if stmt and not stmt.startswith("--"):
        statements.append(stmt)
    return statements


async def _run_schema(conn: asyncpg.Connection) -> None:
    """Execute schema SQL for Neon (and any Postgres with pgvector). Handles DO $$ blocks correctly."""
    from pathlib import Path

    schema_path = Path(__file__).resolve().parent / "schema.sql"
    if not schema_path.exists():
        return
    sql = schema_path.read_text(encoding="utf-8")
    statements = _split_sql_statements(sql)
    for stmt in statements:
        if stmt:
            await conn.execute(stmt)


async def close_db() -> None:
    """Close the connection pool. Call once at shutdown."""
    global _pool
    if _pool is not None:
        try:
            await asyncio.wait_for(_pool.close(), timeout=10)
        except asyncio.TimeoutError:
            logger.warning("Pool close timed out after 10s")
        _pool = None


async def check_db() -> bool:
    """
    Verify database connectivity (e.g. for health checks).
    Returns True if a simple query succeeds.
    """
    try:
        pool = await get_pool()
        async with (await pool.acquire()) as conn:
            await conn.fetchval("SELECT 1")
        return True
    except Exception:
        return False
