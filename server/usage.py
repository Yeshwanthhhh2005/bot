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
    check_agentic_allowed   — raise 402 when plan lacks allow_agentic
    get_rate_limit_for_user — return rate_limit_per_min from plan
    increment_query_usage   — upsert query_count for current month
    increment_document_usage — upsert document_count for current month
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException

logger = logging.getLogger(__name__)

# Set MOCK_BILLING=true in .env to bypass all plan/quota checks (dev only)
_MOCK_BILLING = os.getenv("MOCK_BILLING", "false").lower() in ("1", "true", "yes")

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
    "allow_agentic": False,
    "max_agentic_tools_per_project": 0,
    "max_agentic_calls_per_month": 0,
    "analytics_level": "basic",
    "themes_available": "limited",
    "support_level": "none",
    "price_usd_cents": 0,
    "price_inr_paise": 0,
}


# ── RAG breadth tiers ─────────────────────────────────────────────────────────
# Higher tiers get a wider retrieval window and a larger output budget, which
# is what makes "list everything in my docs" queries comprehensive.  Lower tiers
# stay on the conservative settings — both to control cost and as a real
# product differentiator.
#
# Plans not listed here fall through to the "lower" profile.
HIGHER_TIER_PLAN_IDS: set[str] = {"pro", "business", "scale", "enterprise"}

RAG_TIER_PROFILES: dict[str, dict] = {
    "lower": {
        "top_k": 10,
        "max_context_chars": 15000,
        "max_tokens": {"short": 300, "medium": 800, "detailed": 1500},
    },
    "higher": {
        "top_k": 50,
        "max_context_chars": 100000,
        "max_tokens": {"short": 500, "medium": 1500, "detailed": 4096},
    },
}


def get_rag_profile(plan_id: str | None) -> dict:
    """Return the RAG breadth profile (top_k, context cap, output cap) for a plan."""
    tier = "higher" if (plan_id or "").lower() in HIGHER_TIER_PLAN_IDS else "lower"
    return RAG_TIER_PROFILES[tier]


def max_tokens_for(profile: dict, response_length: str | None) -> int:
    """Look up the output-token cap from a profile's max_tokens map."""
    return profile["max_tokens"].get((response_length or "medium"), profile["max_tokens"]["medium"])


async def get_rag_profile_for_project(pool, project_id: UUID) -> dict:
    """Resolve the owner's plan from a project_id and return its RAG profile.

    Falls back to the lower-tier profile on any lookup error so a degraded
    plan-table query never hands a free user the higher-tier breadth budget.
    """
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT user_id FROM projects WHERE id = $1", project_id
            )
        if row and row["user_id"]:
            plan = await get_plan_for_user(pool, row["user_id"])
            return get_rag_profile(plan.get("id"))
    except Exception as e:
        logger.warning("get_rag_profile_for_project failed for %s: %s", project_id, e)
    return get_rag_profile(None)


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
                          p.allow_url_scraping, p.allow_agentic, p.analytics_level,
                          p.themes_available, p.support_level, p.price_usd_cents,
                          p.price_inr_paise,
                          COALESCE(p.max_agentic_tools_per_project, 0) AS max_agentic_tools_per_project,
                          COALESCE(p.max_agentic_calls_per_month, 0) AS max_agentic_calls_per_month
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
    if _MOCK_BILLING:
        return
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
    if _MOCK_BILLING:
        return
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
    if _MOCK_BILLING:
        return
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
    if _MOCK_BILLING:
        return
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
    if _MOCK_BILLING:
        return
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
    if _MOCK_BILLING:
        return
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
    "agentic": "Agentic bot",
}


async def check_feature_access(pool, user_id: UUID, feature: str) -> None:
    """Check boolean feature flags.
    feature: 'streaming' | 'handoff' | 'export' | 'remove_branding' | 'custom_css' | 'url_scraping'
    Raises HTTP 402 if feature not allowed on current plan.
    """
    if _MOCK_BILLING:
        return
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
        "agentic": "allow_agentic",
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


_ALLOWED_AGENTIC_MODELS: frozenset[str] = frozenset({"gpt-4o", "gpt-4o-mini", "gpt-5"})
_GPT5_REQUIRED_PLAN = "business"


async def check_agentic_model_allowed(pool, user_id: UUID, model: str) -> None:
    """Raise HTTP 400 for unknown models; HTTP 402 if gpt-5 on a non-Business plan."""
    if _MOCK_BILLING:
        return
    if model not in _ALLOWED_AGENTIC_MODELS:
        from fastapi import HTTPException as _HTTPException
        raise _HTTPException(
            400,
            detail=f"Model must be one of: {', '.join(sorted(_ALLOWED_AGENTIC_MODELS))}",
        )
    if model == "gpt-5":
        plan = await get_plan_for_user(pool, user_id)
        if plan.get("name", "Free").lower() != _GPT5_REQUIRED_PLAN:
            raise _upgrade_error(
                plan.get("id", "free"),
                "gpt-5 is only available on the Business plan. Upgrade to use it.",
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


async def check_agentic_allowed(pool, user_id: UUID) -> None:
    """Raise HTTP 402 if the user's plan does not include agentic bot creation."""
    if _MOCK_BILLING:
        return
    await check_feature_access(pool, user_id, "agentic")


async def check_agentic_call_quota(pool, project_id: UUID) -> None:
    """Raise HTTP 402 if the project owner has exhausted their monthly agentic call budget.
    Set MOCK_BILLING=true to bypass this check.

    Counts tool_executions created this calendar month across ALL of the owner's
    agentic projects (the limit is per subscription, not per project).
    """
    if _MOCK_BILLING:
        return
    month_start = datetime.now(timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    try:
        async with pool.acquire() as conn:
            owner_row = await conn.fetchrow(
                "SELECT user_id FROM projects WHERE id = $1", project_id
            )
        if not owner_row:
            return  # project not found — let other guards handle it
        user_id: UUID = owner_row["user_id"]
    except Exception as exc:
        logger.warning("check_agentic_call_quota: DB error looking up project %s: %s", project_id, exc)
        return  # non-fatal

    plan = await get_plan_for_user(pool, user_id)
    limit = int(plan.get("max_agentic_calls_per_month") or 0)
    if limit <= 0:
        # Plan doesn't include agentic at all — allow_agentic gate handles this separately
        return

    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """SELECT count(*) AS n
                   FROM tool_executions te
                   JOIN projects p ON p.id = te.project_id
                   WHERE p.user_id = $1
                     AND te.created_at >= $2""",
                user_id, month_start,
            )
        used = int(row["n"]) if row else 0
    except Exception as exc:
        logger.warning("check_agentic_call_quota: DB error counting executions for %s: %s", user_id, exc)
        return  # non-fatal: let the turn proceed

    if used >= limit:
        plan_name = plan.get("name", "current")
        from server.analytics import log_event
        log_event("agentic_quota_exceeded", {"project_id": str(project_id), "user_id": str(user_id), "used": used, "limit": limit})
        raise HTTPException(
            status_code=402,
            detail={
                "detail": "Agentic call quota exceeded for this billing period",
                "used": used,
                "limit": limit,
                "upgrade_url": "/pricing",
                "current_plan": plan.get("id", "free"),
                "plan_name": plan_name,
            },
        )


async def check_monthly_usd_budget(pool, project_id: UUID) -> None:
    """
    Raise HTTP 402 when the project's *or* the global default monthly USD
    spend cap has been reached. Aggregates ``cost_usd`` from ``agentic_turns``
    for the current calendar month.

    Per-project ``projects.monthly_usd_budget`` overrides the global
    ``DEFAULT_MONTHLY_USD_BUDGET``. 0 = no cap.
    """
    if _MOCK_BILLING:
        return

    from server.config import get_settings
    default_cap = float(getattr(get_settings(), "default_monthly_usd_budget", 0.0) or 0.0)

    month_start = datetime.now(timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )

    # A spend cap that fails open on connectivity blips is no spend cap at
    # all — a runaway agent could burn through any budget while the DB is
    # flaky. We therefore split error handling: missing table/column (i.e.
    # the deployment hasn't applied migration 013 yet) is an explicit
    # "feature off" path, but every other DB error fails CLOSED with 503 so
    # the caller has to slow down rather than free-running.
    try:
        import asyncpg  # type: ignore
        _UndefinedTable = asyncpg.exceptions.UndefinedTableError
        _UndefinedColumn = asyncpg.exceptions.UndefinedColumnError
    except Exception:
        _UndefinedTable = _UndefinedColumn = type("_None", (Exception,), {})  # type: ignore

    try:
        async with pool.acquire() as conn:
            proj = await conn.fetchrow(
                """SELECT COALESCE(monthly_usd_budget, 0) AS cap
                   FROM projects WHERE id = $1""",
                project_id,
            )
            project_cap = float(proj["cap"]) if proj else 0.0
            cap = project_cap if project_cap > 0 else default_cap
            if cap <= 0:
                return

            row = await conn.fetchrow(
                """SELECT COALESCE(SUM(cost_usd), 0) AS spent
                   FROM agentic_turns
                   WHERE project_id = $1 AND created_at >= $2""",
                project_id, month_start,
            )
            spent = float(row["spent"]) if row else 0.0
    except (_UndefinedTable, _UndefinedColumn) as exc:
        # Migration 013 not applied yet — feature genuinely unavailable.
        logger.warning(
            "check_monthly_usd_budget: schema missing — feature disabled until migration 013 is applied (%s)",
            exc,
        )
        return
    except Exception as exc:
        # Connectivity / pool / transient error: refuse to allow further
        # spend until the DB recovers, rather than silently waiving the cap.
        logger.error(
            "check_monthly_usd_budget: DB error while checking project=%s — failing closed: %s",
            project_id, exc,
        )
        raise HTTPException(
            status_code=503,
            detail="Spend cap check temporarily unavailable. Please retry in a moment.",
        )

    if spent >= cap:
        from server.analytics import log_event
        log_event(
            "usd_budget_exceeded",
            {"project_id": str(project_id), "spent_usd": spent, "cap_usd": cap},
        )
        raise HTTPException(
            status_code=402,
            detail={
                "detail": "Monthly spend cap reached for this project",
                "spent_usd": round(spent, 2),
                "cap_usd": cap,
            },
        )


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
