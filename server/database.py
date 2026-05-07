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
from contextlib import asynccontextmanager
from typing import AsyncGenerator
from uuid import UUID

import asyncpg
from pgvector.asyncpg import register_vector

from server.config import get_settings

logger = logging.getLogger(__name__)

# Global pool; set during lifespan, used by routes
_pool: asyncpg.Pool | None = None

# Neon can be slow on first connect; keep per-attempt timeout modest so startup doesn't block forever
CONNECT_TIMEOUT = 15
INIT_DB_RETRIES = 3
INIT_DB_RETRY_DELAY = 2


def _is_neon_or_ssl_required(database_url: str) -> bool:
    """True if URL is Neon or explicitly requires SSL (Neon requires SSL)."""
    url_lower = (database_url or "").lower()
    return "neon.tech" in url_lower or "sslmode=require" in url_lower


def _mask_database_url(url: str) -> str:
    """Return a safe-to-log version of the connection string (user/password replaced by ***)."""
    from urllib.parse import urlparse, urlunparse
    try:
        p = urlparse(url)
        if p.netloc and "@" in p.netloc:
            # netloc is user:pass@host:port; mask credentials
            netloc = "***:***@" + p.netloc.split("@", 1)[-1]
        else:
            netloc = p.netloc or "***"
        return urlunparse((p.scheme, netloc, p.path or "", "", p.query or "", p.fragment or ""))
    except Exception:
        return "***"


async def get_pool() -> asyncpg.Pool:
    """Return the application connection pool. Lazy-initializes if startup init failed."""
    global _pool
    if _pool is not None:
        return _pool
    # Startup init failed (e.g. DNS flake); try once more on first request
    logger.info("get_pool: pool not initialized at startup, retrying init_db now...")
    pool = await init_db()
    if pool is None:
        raise RuntimeError("Database pool not initialized")
    return pool


async def _init_connection(conn: asyncpg.Connection) -> None:
    """Register pgvector + JSON/JSONB codecs on each new pool connection.

    Without the JSON/JSONB codecs, asyncpg returns those columns as raw strings,
    which breaks any code that treats the value as a dict (e.g. the webhook
    engine's `row["trigger_config"].get(...)`). With them, JSONB arrives as
    native Python dicts/lists.

    The encoder passes pre-serialized strings through untouched so that
    existing call sites that already do `json.dumps(...)` and bind via
    `$N::jsonb` keep working — only fresh dicts/lists get serialized here.
    """
    import json as _json

    def _jsonb_encode(value):
        if isinstance(value, (str, bytes)):
            return value
        return _json.dumps(value)

    await register_vector(conn)
    await conn.set_type_codec(
        "jsonb", encoder=_jsonb_encode, decoder=_json.loads, schema="pg_catalog"
    )
    await conn.set_type_codec(
        "json", encoder=_jsonb_encode, decoder=_json.loads, schema="pg_catalog"
    )


async def init_db() -> asyncpg.Pool | None:
    """
    Initialize database pool lazily on first use (avoids Windows asyncpg pool creation issues).
    Neon: use DATABASE_URL from Neon Console (pooled connection recommended); SSL enabled automatically.
    """
    global _pool
    settings = get_settings()
    database_url = (settings.database_url or "").strip()
    if not database_url:
        logger.warning(
            "DATABASE_URL is not set. Set it in .env (project root) to your Neon connection string (https://console.neon.tech)."
        )
        return None

    # asyncpg can fail with channel_binding=require on some SSL stacks; use sslmode=require only for compatibility
    if "channel_binding=require" in database_url:
        database_url = database_url.replace("channel_binding=require", "channel_binding=disable").replace("&&", "&").replace("?&", "?")
        logger.info("Using channel_binding=disable for asyncpg compatibility")

    logger.info("DATABASE_URL (masked): %s", _mask_database_url(database_url))
    try:
        from urllib.parse import urlparse
        p = urlparse(database_url)
        logger.info("Database will connect lazily at first use: %s", p.hostname or "?")
    except Exception:
        pass

    # Create extension and schema with a single connection (not pool-based)
    ssl_ctx = None
    if _is_neon_or_ssl_required(database_url):
        ssl_ctx = ssl.create_default_context()
        logger.info("Database SSL enabled (Neon or sslmode=require)")

    # Retry schema setup (DNS can be flaky on Windows)
    last_error = None
    for attempt in range(1, INIT_DB_RETRIES + 1):
        try:
            if attempt > 1:
                logger.info("Schema setup retry %s/%s...", attempt, INIT_DB_RETRIES)
                await asyncio.sleep(INIT_DB_RETRY_DELAY)
            logger.info("Creating vector extension...")
            conn = await asyncpg.connect(database_url, ssl=ssl_ctx, timeout=CONNECT_TIMEOUT)
            try:
                await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
                logger.info("Vector extension ready")
                await _run_schema(conn)
                await _ensure_hnsw_index(conn)
                logger.info("Schema ready")
                break  # Success
            finally:
                await conn.close()
        except Exception as e:
            last_error = e
            logger.error("Schema setup attempt %s failed: %s: %s", attempt, type(e).__name__, str(e))
    else:
        # All retries exhausted
        logger.warning("Schema setup failed after %s attempts. Running without database.", INIT_DB_RETRIES)
        return None

    # Now create the actual pool for production use
    try:
        logger.info("Creating connection pool...")
        pool = await asyncpg.create_pool(
            database_url,
            min_size=settings.database_pool_min_size,
            max_size=settings.database_pool_max_size,
            init=_init_connection,
            ssl=ssl_ctx,
            timeout=CONNECT_TIMEOUT,
        )
        _pool = pool
        logger.info("Database pool ready for production use.")
        return _pool
    except Exception as e:
        logger.error("Pool creation failed: %s: %s", type(e).__name__, str(e))
        logger.warning("Will retry pool creation on first database request.")
        return None  # App runs but will fail on first DB access, triggering retry


async def _ensure_hnsw_index(conn: asyncpg.Connection) -> None:
    """Phase 7: Create HNSW index on chunks.embedding if supported (pgvector 0.5+)."""
    try:
        await asyncio.wait_for(
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops)"
            ),
            timeout=10
        )
        logger.info("HNSW index on chunks.embedding created or already exists")
    except asyncio.TimeoutError:
        logger.warning("HNSW index creation timed out (Neon may not support HNSW yet)")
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


@asynccontextmanager
async def project_context_conn(
    project_id: str | UUID,
    pool: asyncpg.Pool | None = None,
) -> AsyncGenerator[asyncpg.Connection, None]:
    """Acquire a connection and bind ``app.current_project_id`` for RLS enforcement.

    Postgres RLS policies on tenant tables use ``current_setting('app.current_project_id', true)``
    to restrict rows to the given project.  This helper sets the session variable on checkout
    and clears it in a ``finally`` block so the connection returns to the pool clean.

    Background workers and internal tasks should use plain ``pool.acquire()`` — their connections
    carry no project context, so the RLS "bypass when unset" clause lets them see all rows.

    Usage::

        async with project_context_conn(project_id, pool) as conn:
            rows = await conn.fetch("SELECT * FROM documents WHERE project_id = $1", project_id)
    """
    if pool is None:
        pool = await get_pool()

    async with pool.acquire() as conn:
        await conn.execute(
            "SELECT set_config('app.current_project_id', $1, false)",
            str(project_id),
        )
        try:
            yield conn
        finally:
            # Clear context before the connection is returned to the pool.
            # Swallow errors here so they never mask the original exception.
            try:
                await conn.execute(
                    "SELECT set_config('app.current_project_id', '', false)"
                )
            except Exception:
                pass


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
    Falls back to direct connection if pool unavailable.
    """
    try:
        # Try pool first
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.fetchval("SELECT 1")
        return True
    except (RuntimeError, Exception) as e:
        logger.debug(f"Pool check failed ({type(e).__name__}), trying direct connection...")
        # Pool not available; try direct connection
        try:
            settings = get_settings()
            database_url = (settings.database_url or "").strip()
            if not database_url:
                logger.warning("DATABASE_URL not set in check_db fallback")
                return False

            if "channel_binding=require" in database_url:
                database_url = database_url.replace("channel_binding=require", "channel_binding=disable").replace("&&", "&").replace("?&", "?")

            ssl_ctx = None
            if _is_neon_or_ssl_required(database_url):
                ssl_ctx = ssl.create_default_context()

            logger.debug("Attempting direct asyncpg connection for health check...")
            conn = await asyncpg.connect(database_url, ssl=ssl_ctx, timeout=CONNECT_TIMEOUT)
            try:
                await conn.fetchval("SELECT 1")
                logger.debug("Direct connection successful")
                return True
            finally:
                await conn.close()
        except Exception as e:
            logger.debug(f"Direct connection failed: {type(e).__name__}: {e}")
            return False
