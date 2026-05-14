"""
Tenant-scoped connection helpers.

Routes that handle data belonging to a specific project should use
``acquire_for_project(project_id)`` (or the FastAPI ``TenantConn`` dependency)
instead of the bare ``pool.acquire()``. Doing so:

  - sets the Postgres session variable ``app.current_project_id`` so RLS
    policies declared in ``schema.sql`` actually enforce row-level isolation;
  - keeps connections clean — the variable is reset in a ``finally`` block;
  - lets us remove the "bypass when unset" clause from the schema once every
    tenant-scoped route has migrated.

Background workers, admin endpoints, and other code that genuinely needs
multi-project visibility continue to use ``pool.acquire()`` — that path is
unchanged.

Migration pattern (per route):

    BEFORE
        async with pool.acquire() as conn:
            row = await conn.fetchrow("SELECT ... WHERE project_id=$1", project_id)

    AFTER
        async with acquire_for_project(project_id) as conn:
            # RLS now enforces project_id scoping on every query against
            # a tenant table. The explicit WHERE clause stays as belt-and-
            # braces; if it were missing, Postgres would still refuse to
            # leak other projects' rows.
            row = await conn.fetchrow("SELECT ... WHERE project_id=$1", project_id)
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncGenerator
from uuid import UUID

import asyncpg
from fastapi import Depends, HTTPException, Path

from server.database import get_pool, project_context_conn


@asynccontextmanager
async def acquire_for_project(
    project_id: str | UUID,
) -> AsyncGenerator[asyncpg.Connection, None]:
    """Yield a tenant-scoped connection with RLS engaged for *project_id*."""
    async with project_context_conn(project_id) as conn:
        yield conn


# ── FastAPI dependency ────────────────────────────────────────────────────

class TenantConnFactory:
    """
    Dependency that returns a callable producing tenant-scoped connections.

    Usage::

        @router.get("/projects/{project_id}/customers")
        async def list_customers(
            project_id: UUID,
            tenant_conn: TenantConnFactory = Depends(get_tenant_conn),
        ):
            async with tenant_conn(project_id) as conn:
                rows = await conn.fetch(...)
    """

    def __init__(self) -> None:
        # Cache the pool reference so the factory doesn't re-resolve it per call.
        self._pool: asyncpg.Pool | None = None

    def __call__(
        self, project_id: str | UUID
    ) -> "AsyncGeneratorContextManager":  # type: ignore[name-defined]
        return acquire_for_project(project_id)


_singleton = TenantConnFactory()


def get_tenant_conn() -> TenantConnFactory:
    return _singleton


# ── Path-scoped dependency that resolves project_id from the URL ─────────

class TenantConn:
    """
    Bound (project_id, factory) pair you can call directly inside a route.

    ::

        @router.get("/projects/{project_id}/foo")
        async def foo(tdb: TenantConn = Depends(tenant_db_from_path)):
            async with tdb() as conn:
                ...
    """

    def __init__(self, project_id: UUID) -> None:
        self.project_id = project_id

    def __call__(self):
        return acquire_for_project(self.project_id)


def tenant_db_from_path(project_id: UUID = Path(...)) -> TenantConn:
    """Resolve project_id from the path param and return a TenantConn."""
    return TenantConn(project_id)


# ── Pre-flight check used by some integration tests ──────────────────────

async def verify_pool_is_rls_ready() -> bool:
    """Return True if the pool can acquire a connection and set the RLS var."""
    pool = await get_pool()
    if pool is None:
        return False
    try:
        async with project_context_conn("00000000-0000-0000-0000-000000000000", pool) as conn:
            val = await conn.fetchval("SELECT current_setting('app.current_project_id', true)")
            return bool(val)
    except Exception:
        return False


__all__ = [
    "acquire_for_project",
    "TenantConn",
    "TenantConnFactory",
    "get_tenant_conn",
    "tenant_db_from_path",
    "verify_pool_is_rls_ready",
]


# Silence unused-import warning for HTTPException — kept for future use
# when we add a "no project_id in path" guard.
_ = HTTPException
