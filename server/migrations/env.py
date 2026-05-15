"""
Alembic migration environment — configured for asyncpg (async engine).
DATABASE_URL is read from the environment (same var used by the app).
"""
from __future__ import annotations

import asyncio
import os
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

# Load .env so DATABASE_URL is available when running `alembic` from the CLI
try:
    from dotenv import load_dotenv

    _root = Path(__file__).resolve().parent.parent.parent
    load_dotenv(_root / ".env", override=True)
except ImportError:
    pass

# Alembic Config object (gives access to alembic.ini values)
config = context.config

# Inject DATABASE_URL from environment into the ini option
_db_url = os.environ.get("DATABASE_URL", "")
if _db_url:
    config.set_main_option("sqlalchemy.url", _db_url)

# Set up logging from alembic.ini
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# We don't use SQLAlchemy models (app uses raw asyncpg), so target_metadata is None.
# Alembic will only run the explicit op.* calls in each migration file.
target_metadata = None


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (emit SQL without a live connection)."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


def _normalise_url_for_asyncpg(url: str) -> tuple[str, dict]:
    """
    Convert a libpq-style ``postgresql://…?sslmode=require`` URL into a form
    asyncpg can consume.

    libpq accepts ``sslmode=require`` as a query parameter; asyncpg does NOT —
    it expects ``ssl=true`` (or an explicit SSL context). Without this
    conversion, ``alembic upgrade head`` against Neon, Supabase, Heroku, etc.
    fails with ``TypeError: connect() got an unexpected keyword argument
    'sslmode'``. This bit us pre-deploy.
    """
    from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    if not url.startswith("postgresql://"):
        return url, {}

    parsed = urlparse(url)
    params = dict(parse_qsl(parsed.query, keep_blank_values=True))

    # Translate libpq sslmode → asyncpg ssl flag.
    sslmode = params.pop("sslmode", "").lower()
    connect_args: dict = {}
    if sslmode in ("require", "verify-ca", "verify-full"):
        connect_args["ssl"] = True
    elif sslmode in ("disable", ""):
        # Leave default behaviour to asyncpg.
        pass
    elif sslmode == "allow" or sslmode == "prefer":
        connect_args["ssl"] = True  # tightest interpretation

    # asyncpg also doesn't understand channel_binding / application_name on
    # the URL — strip and surface via connect_args if present.
    for libpq_only in ("channel_binding", "gssencmode", "krbsrvname"):
        params.pop(libpq_only, None)
    if "application_name" in params:
        connect_args["server_settings"] = {"application_name": params.pop("application_name")}

    new_query = urlencode(params)
    new_url = urlunparse((
        "postgresql+asyncpg",
        parsed.netloc,
        parsed.path,
        parsed.params,
        new_query,
        parsed.fragment,
    ))
    return new_url, connect_args


async def run_async_migrations() -> None:
    """Run migrations using an async engine (asyncpg driver)."""
    raw_url = config.get_main_option("sqlalchemy.url", "")
    url, connect_args = _normalise_url_for_asyncpg(raw_url)

    connectable = async_engine_from_config(
        {"sqlalchemy.url": url},
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Entry point for online migration mode."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
