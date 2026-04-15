"""
Plan enforcement and usage tracking.

Exports:
    get_plan_for_user       — full plan row (cached 60s per user)
    check_query_limit       — raise 402 if monthly queries >= limit
    check_document_limit    — raise 402 if doc count >= limit
    check_project_limit     — raise 402 if project count >= limit
    check_api_key_limit     — raise 402 if api_key count >= limit (0 = no access)
    check_file_size_limit   — raise 402 if file_size_bytes > plan max_file_size_mb
    check_scrape_limit      — raise 402 if scraping not allowed or page_count > max
    check_feature_access    — raise 402 for boolean feature flags
    get_rate_limit_for_user — return rate_limit_per_min from plan
    increment_query_usage   — upsert query_count for current month
    increment_document_usage — upsert document_count for current month
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException

logger = logging.getLogger(__name__)

# ── Plan cache (Redis-backed with in-memory fallback, TTL 60s) ────────────────
_plan_cache_instance = None


def _get_plan_cache():
    global _plan_cache_instance
    if _plan_cache_instance is None:
        from server.cache import _make_cache
        _plan_cache_instance = _make_cache("plan", ttl=60.0, maxsize=1000)
    return _plan_cache_instance

_FREE_PLAN: dict = {
    "id": "free",
    "name": "Free",
    "query_limit": 100,
    "document_limit": 3,
    "project_limit": 1,
    "max_file_size_mb": 5,
    "max_api_keys": 0,
    "max_scrape_pages": 0,
    "rate_limit_per_min": 5,
    "allow_streaming": False,
    "allow_handoff": False,
    "allow_export": False,
    "allow_remove_branding": False,
    "allow_custom_css": False,
    "allow_url_scraping": False,
    "analytics_level": "basic",
    "themes_available": "limited",
    "support_level": "none",
    "price_usd_cents": 0,
    "price_inr_paise": 0,
}


def _current_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def _upgrade_error(current_plan: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=402,
        detail={
            "detail": message,
            "upgrade_url": "/pricing",
            "current_plan": current_plan,
        },
    )


async def get_plan_for_user(pool, user_id: UUID) -> dict:
    """Return the full plan row for the user's active subscription.
    Falls back to free plan defaults if no subscription exists.
    Cached per user_id with a 60-second TTL.
    """
    cache = _get_plan_cache()
    key = str(user_id)
    cached = await cache.aget(key)
    if cached is not None:
        return cached

    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """SELECT p.id, p.name, p.query_limit, p.document_limit, p.project_limit,
                          p.max_file_size_mb, p.max_api_keys, p.max_scrape_pages,
                          p.rate_limit_per_min, p.allow_streaming, p.allow_handoff,
                          p.allow_export, p.allow_remove_branding, p.allow_custom_css,
                          p.allow_url_scraping, p.analytics_level, p.themes_available,
                          p.support_level, p.price_usd_cents, p.price_inr_paise
                   FROM subscriptions s
                   JOIN plans p ON p.id = s.plan_id
                   WHERE s.user_id = $1""",
                user_id,
            )
        if not row:
            plan = dict(_FREE_PLAN)
        else:
            plan = dict(row)
    except Exception as e:
        logger.warning("get_plan_for_user failed for %s: %s — using free plan defaults", user_id, e)
        plan = dict(_FREE_PLAN)

    await cache.aset(key, plan)
    return plan


def invalidate_plan_cache(user_id: UUID) -> None:
    """Remove a user's plan from the cache (call after subscription changes)."""
    _get_plan_cache().delete(str(user_id))


async def check_query_limit(pool, user_id: UUID) -> None:
    """Raise HTTP 402 if monthly query count >= plan's query_limit."""
    plan = await get_plan_for_user(pool, user_id)
    limit = plan["query_limit"]
    month = _current_month()
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT query_count FROM usage_tracking WHERE user_id = $1 AND month = $2",
                user_id, month,
            )
        used = int(row["query_count"]) if row else 0
    except Exception as e:
        logger.warning("check_query_limit: DB error for %s: %s", user_id, e)
        return  # non-fatal: allow request through

    if used >= limit:
        plan_id = plan.get("id", "free")
        plan_name = plan.get("name", "Free")
        raise _upgrade_error(
            plan_id,
            f"Your {plan_name} plan allows {limit:,} queries/month. "
            f"You've used {used:,}. Upgrade to continue.",
        )


async def check_document_limit(pool, user_id: UUID) -> None:
    """Raise HTTP 402 if document count >= plan's document_limit."""
    plan = await get_plan_for_user(pool, user_id)
    limit = plan["document_limit"]
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """SELECT count(*) AS n FROM documents d
                   JOIN projects p ON p.id = d.project_id
                   WHERE p.user_id = $1""",
                user_id,
            )
        used = int(row["n"]) if row else 0
    except Exception as e:
        logger.warning("check_document_limit: DB error for %s: %s", user_id, e)
        return

    if used >= limit:
        plan_id = plan.get("id", "free")
        plan_name = plan.get("name", "Free")
        raise _upgrade_error(
            plan_id,
            f"Your {plan_name} plan allows {limit:,} documents. "
            f"You've uploaded {used:,}. Upgrade to add more.",
        )


async def check_project_limit(pool, user_id: UUID) -> None:
    """Raise HTTP 402 if project count >= plan's project_limit."""
    plan = await get_plan_for_user(pool, user_id)
    limit = plan["project_limit"]
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT count(*) AS n FROM projects WHERE user_id = $1",
                user_id,
            )
        used = int(row["n"]) if row else 0
    except Exception as e:
        logger.warning("check_project_limit: DB error for %s: %s", user_id, e)
        return

    if used >= limit:
        plan_id = plan.get("id", "free")
        plan_name = plan.get("name", "Free")
        raise _upgrade_error(
            plan_id,
            f"Your {plan_name} plan allows {limit:,} project(s). "
            f"You have {used:,}. Upgrade to create more.",
        )


async def check_api_key_limit(pool, user_id: UUID) -> None:
    """Raise HTTP 402 if API key count >= max_api_keys.
    If max_api_keys=0, always raise (API access not available on this plan).
    """
    plan = await get_plan_for_user(pool, user_id)
    max_keys = plan["max_api_keys"]
    plan_id = plan.get("id", "free")
    plan_name = plan.get("name", "Free")

    if max_keys == 0:
        raise _upgrade_error(
            plan_id,
            f"API access is not available on the {plan_name} plan. Upgrade to create API keys.",
        )

    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT count(*) AS n FROM api_keys WHERE user_id = $1",
                user_id,
            )
        used = int(row["n"]) if row else 0
    except Exception as e:
        logger.warning("check_api_key_limit: DB error for %s: %s", user_id, e)
        return

    if used >= max_keys:
        raise _upgrade_error(
            plan_id,
            f"Your {plan_name} plan allows {max_keys:,} API key(s). "
            f"You have {used:,}. Upgrade to create more.",
        )


async def check_file_size_limit(pool, user_id: UUID, file_size_bytes: int) -> None:
    """Raise HTTP 402 if file_size_bytes exceeds plan's max_file_size_mb."""
    plan = await get_plan_for_user(pool, user_id)
    max_mb = plan["max_file_size_mb"]
    max_bytes = max_mb * 1024 * 1024

    if file_size_bytes > max_bytes:
        plan_id = plan.get("id", "free")
        plan_name = plan.get("name", "Free")
        actual_mb = round(file_size_bytes / (1024 * 1024), 1)
        raise _upgrade_error(
            plan_id,
            f"Your {plan_name} plan allows files up to {max_mb} MB. "
            f"This file is {actual_mb} MB. Upgrade for larger file uploads.",
        )


async def check_scrape_limit(pool, user_id: UUID, page_count: int) -> None:
    """Raise HTTP 402 if URL scraping is not allowed or page_count exceeds max_scrape_pages."""
    plan = await get_plan_for_user(pool, user_id)
    plan_id = plan.get("id", "free")
    plan_name = plan.get("name", "Free")

    if not plan["allow_url_scraping"]:
        raise _upgrade_error(
            plan_id,
            f"URL scraping is not available on the {plan_name} plan. Upgrade to scrape URLs.",
        )

    max_pages = plan["max_scrape_pages"]
    if page_count > max_pages:
        raise _upgrade_error(
            plan_id,
            f"Your {plan_name} plan allows scraping up to {max_pages:,} page(s). "
            f"This request would scrape {page_count:,}. Upgrade for more pages.",
        )


_FEATURE_LABELS: dict[str, str] = {
    "streaming": "Streaming responses",
    "handoff": "Human handoff",
    "export": "Analytics export",
    "remove_branding": "Remove branding",
    "custom_css": "Custom CSS",
    "url_scraping": "URL scraping",
}


async def check_feature_access(pool, user_id: UUID, feature: str) -> None:
    """Check boolean feature flags.
    feature: 'streaming' | 'handoff' | 'export' | 'remove_branding' | 'custom_css' | 'url_scraping'
    Raises HTTP 402 if feature not allowed on current plan.
    """
    plan = await get_plan_for_user(pool, user_id)
    plan_id = plan.get("id", "free")
    plan_name = plan.get("name", "Free")

    col_map = {
        "streaming": "allow_streaming",
        "handoff": "allow_handoff",
        "export": "allow_export",
        "remove_branding": "allow_remove_branding",
        "custom_css": "allow_custom_css",
        "url_scraping": "allow_url_scraping",
    }
    col = col_map.get(feature)
    if col is None:
        logger.warning("check_feature_access: unknown feature '%s'", feature)
        return

    if not plan.get(col, False):
        label = _FEATURE_LABELS.get(feature, feature)
        raise _upgrade_error(
            plan_id,
            f"{label} is not available on the {plan_name} plan. Upgrade to use this feature.",
        )


async def get_rate_limit_for_user(pool, user_id: UUID) -> int:
    """Return rate_limit_per_min from the user's plan. Default 5 for free."""
    try:
        plan = await get_plan_for_user(pool, user_id)
        return int(plan.get("rate_limit_per_min", 5))
    except Exception as e:
        logger.warning("get_rate_limit_for_user: error for %s: %s", user_id, e)
        return 5


async def increment_query_usage(pool, user_id: UUID) -> None:
    """Upsert query_count for current month (increments by 1)."""
    month = _current_month()
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO usage_tracking (user_id, month, query_count, document_count)
                   VALUES ($1, $2, 1, 0)
                   ON CONFLICT (user_id, month) DO UPDATE
                   SET query_count = usage_tracking.query_count + 1""",
                user_id, month,
            )
    except Exception as e:
        logger.warning("increment_query_usage: failed for %s: %s", user_id, e)


async def increment_document_usage(pool, user_id: UUID) -> None:
    """Upsert document_count for current month (increments by 1)."""
    month = _current_month()
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO usage_tracking (user_id, month, query_count, document_count)
                   VALUES ($1, $2, 0, 1)
                   ON CONFLICT (user_id, month) DO UPDATE
                   SET document_count = usage_tracking.document_count + 1""",
                user_id, month,
            )
    except Exception as e:
        logger.warning("increment_document_usage: failed for %s: %s", user_id, e)
