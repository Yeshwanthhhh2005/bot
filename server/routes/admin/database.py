"""Admin: database health & storage for our two managed datastores.

We run on two providers:
  • Neon   — the application Postgres (everything: users, projects, messages,
             subscriptions, transactions …) reached via DATABASE_URL.
  • Supabase — the auth/identity service reached over its REST API.

This endpoint live-probes BOTH and returns availability + the real numbers we
can read ourselves (Neon DB size, table breakdown, connections, version; Supabase
reachability + GoTrue version). Plan-level storage quotas live only on the
provider consoles, so the page links straight out to them.

  GET /api/admin/database  -> { neon, supabase, checked_at }
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends

from server.admin_auth import AdminCaller, require_roles
from server.database import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/database", tags=["admin-database"])

NEON_CONSOLE = "https://console.neon.tech"


def _supabase_url() -> str:
    return (os.getenv("SUPABASE_URL") or os.getenv("VITE_SUPABASE_URL") or "").rstrip("/")


def _project_ref(url: str) -> str:
    """Supabase project ref is the first label of ``<ref>.supabase.co``."""
    try:
        host = urlparse(url).hostname or ""
        return host.split(".")[0] if host else ""
    except Exception:
        return ""


async def _neon_health() -> dict:
    out: dict = {
        "status": "offline",
        "label": "Neon Postgres",
        "console_url": NEON_CONSOLE,
        "host": None,
        "region": None,
        "version": None,
        "db_size_bytes": None,
        "db_size_pretty": None,
        "active_connections": None,
        "max_connections": None,
        "tables": [],
        "latency_ms": None,
        "error": None,
    }
    # host + region are derivable from the connection string without a DB round-trip.
    # Neon hosts look like: ep-name-1234-pooler.<region>.aws.neon.tech
    try:
        host = urlparse(os.getenv("DATABASE_URL") or "").hostname or ""
        out["host"] = host or None
        parts = host.split(".")
        if "aws" in parts and parts.index("aws") > 0:
            out["region"] = parts[parts.index("aws") - 1]
    except Exception:
        pass

    try:
        t0 = time.perf_counter()
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT pg_database_size(current_database())                      AS size,
                       pg_size_pretty(pg_database_size(current_database()))       AS size_pretty,
                       version()                                                  AS ver,
                       (SELECT count(*) FROM pg_stat_activity
                         WHERE datname = current_database())                      AS conns,
                       current_setting('max_connections')::int                    AS maxc
                """
            )
            tbls = await conn.fetch(
                """
                SELECT c.relname                              AS name,
                       pg_total_relation_size(c.oid)          AS size_bytes,
                       pg_size_pretty(pg_total_relation_size(c.oid)) AS size_pretty,
                       c.reltuples::bigint                    AS rows
                FROM   pg_class c
                JOIN   pg_namespace n ON n.oid = c.relnamespace
                WHERE  c.relkind = 'r' AND n.nspname = 'public'
                ORDER  BY pg_total_relation_size(c.oid) DESC
                LIMIT  12
                """
            )
        out["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        out["status"] = "online"
        out["db_size_bytes"] = int(row["size"])
        out["db_size_pretty"] = row["size_pretty"]
        # version() => "PostgreSQL 16.4 on x86_64-..." — keep just the product+ver.
        out["version"] = (row["ver"] or "").split(" on ")[0] or None
        out["active_connections"] = int(row["conns"])
        out["max_connections"] = int(row["maxc"])
        out["tables"] = [
            {
                "name": r["name"],
                "size_bytes": int(r["size_bytes"]),
                "size_pretty": r["size_pretty"],
                "rows": max(int(r["rows"]), 0),
            }
            for r in tbls
        ]
    except Exception as e:  # noqa: BLE001 — health probe must never raise
        out["error"] = str(e)[:200]
        logger.warning("database health: Neon probe failed: %s", e)
    return out


async def _supabase_health() -> dict:
    url = _supabase_url()
    ref = _project_ref(url)
    out: dict = {
        "status": "offline",
        "label": "Supabase Auth",
        "url": url or None,
        "project_ref": ref or None,
        "dashboard_url": f"https://supabase.com/dashboard/project/{ref}" if ref else "https://supabase.com/dashboard",
        "gotrue_version": None,
        "auth_users": None,
        "latency_ms": None,
        "error": None,
    }
    if not url:
        out["error"] = "SUPABASE_URL not configured"
        return out
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("VITE_SUPABASE_ANON_KEY") or ""
    try:
        t0 = time.perf_counter()
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{url}/auth/v1/health", headers={"apikey": key})
            out["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            if r.status_code < 500:
                out["status"] = "online"
                try:
                    body = r.json()
                    out["gotrue_version"] = body.get("version") or body.get("name")
                except Exception:
                    pass
            # Best-effort total user count (GoTrue exposes X-Total-Count on admin list).
            if key:
                try:
                    ru = await client.get(
                        f"{url}/auth/v1/admin/users",
                        params={"page": 1, "per_page": 1},
                        headers={"apikey": key, "Authorization": f"Bearer {key}"},
                    )
                    tot = ru.headers.get("x-total-count")
                    if tot is not None and tot.isdigit():
                        out["auth_users"] = int(tot)
                except Exception:
                    pass
    except Exception as e:  # noqa: BLE001
        out["error"] = str(e)[:200]
        logger.warning("database health: Supabase probe failed: %s", e)
    return out


@router.get("")
async def database_health(
    _caller: AdminCaller = Depends(require_roles("super_admin", "finance_admin", "analytics_admin")),
) -> dict:
    """Live availability + storage for Neon and Supabase, probed in parallel."""
    neon, supabase = await asyncio.gather(_neon_health(), _supabase_health())
    return {
        "neon": neon,
        "supabase": supabase,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
