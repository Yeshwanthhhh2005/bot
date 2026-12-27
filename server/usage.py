"""
Plan enforcement and quota accounting.

Pricing model (migration 023): monthly subscriptions + a paid-only top-up.

* Free tier: 25 queries, **one-time** (no monthly reset). ``check_query_limit``
  seeds it on first touch and raises 402 when ``subscriptions.remaining_queries``
  hits 0.
* Paid tiers: monthly recurring subscriptions. ``activate_subscription`` RESETS
  ``remaining_queries`` to the plan amount on each renewal (called from the
  Stripe ``invoice.paid`` webhook). Unused queries do NOT roll over.
* Top-ups: ``credit_topup`` adds 100 queries to the balance without touching
  ``plan_id``. Because the renewal reset SETs the balance, top-up queries
  expire at the next cycle (by design — paid users only).
* ``increment_query_usage`` decrements ``remaining_queries`` atomically and
  bumps ``total_queries_used``. The old ``usage_tracking`` row is still
  written for analytics continuity.
* Feature gating (streaming, agentic, file size, …) keys on the user's
  ``last_paid_plan_id`` (the subscription tier), falling back to ``plan_id``.
  ``cancel_subscription`` drops them back to free when Stripe reports the
  subscription deleted.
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
    "query_limit": 25,
    "queries_included": 25,
    "is_one_time": True,
    "document_limit": 3,
    "project_limit": 1,
    "max_file_size_mb": 1,
    "max_api_keys": 0,
    "max_scrape_pages": 5,
    "rate_limit_per_min": 5,
    "allow_streaming": False,
    "allow_handoff": False,
    "allow_export": False,
    "allow_remove_branding": False,
    "allow_custom_css": False,
    "allow_url_scraping": True,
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
# Plans not listed here fall through to the "lower" profile. Only real, seeded
# plan ids appear here — the old "scale"/"enterprise" entries were never created
# in schema.sql, so they matched no rows and were dead weight.
HIGHER_TIER_PLAN_IDS: set[str] = {"pro", "business"}

# Conversation memory (last-5-pairs history) is a Standard-and-above feature.
HISTORY_PLAN_IDS: set[str] = {"standard", "pro", "business"}

# Non-English bot reply language is a Standard-and-above feature.
# Everyone else's bot defaults to English regardless of the saved language.
MULTILANG_PLAN_IDS: set[str] = {"standard", "pro", "business"}


async def plan_includes_multilang(pool, user_id: UUID) -> bool:
    """True if the project owner's plan can set a non-English bot reply language
    (Standard and above). Fails CLOSED (English) on any error."""
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT is_unlimited FROM subscriptions WHERE user_id = $1", user_id
            )
        if row and row["is_unlimited"]:
            return True
    except Exception as e:
        logger.warning("plan_includes_multilang: DB error for %s: %s", user_id, e)
    try:
        plan = await get_plan_for_user(pool, user_id)
        return (plan.get("id") or "free").lower() in MULTILANG_PLAN_IDS
    except Exception:
        return False


async def plan_includes_history(pool, user_id: UUID) -> bool:
    """True if the project owner's plan includes conversation memory (Standard+).

    Admin-granted unlimited/custom plans qualify too. Fails CLOSED (no history)
    on any error so we never inject context for a plan that shouldn't have it.
    """
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT is_unlimited FROM subscriptions WHERE user_id = $1", user_id
            )
        if row and row["is_unlimited"]:
            return True
    except Exception as e:
        logger.warning("plan_includes_history: DB error for %s: %s", user_id, e)
    try:
        plan = await get_plan_for_user(pool, user_id)
        return (plan.get("id") or "free").lower() in HISTORY_PLAN_IDS
    except Exception:
        return False

# ── Cost-optimised RAG profiles ──────────────────────────────────────────────
# top_k went from 10/50 → 6/12 after the LLM-cost audit showed RAG context was
# the single biggest waste line: most questions need 2–4 chunks; sending 50 was
# blowing ~25K input tokens per Pro query without measurably better recall.
# A cheap claim-overlap re-ranker now runs after hybrid retrieval (see
# _retrieve_chunks_hybrid → _rerank_chunks) and trims to the truly relevant
# subset, so smaller top_k doesn't hurt answer quality.
RAG_TIER_PROFILES: dict[str, dict] = {
    "lower": {
        # top_k history: 50 (initial) → 6 (cost audit) → 4 (cost pass) → 8.
        # Last bump back UP after a real bug: NPT-004 questions failed to
        # surface their chunk at top_k=4 because the question 'What is NPT 4'
        # FTS-matches 14 chunks ('npt' & '4'), the precise -004 chunk got
        # buried, and the re-ranker can only re-order what was retrieved.
        # 8 gives the re-ranker enough headroom to recover the right chunk;
        # the cheap claim-overlap rerank then trims down to 3–5 for the LLM.
        # Net cost vs top_k=4 is ~+30% input tokens on the lower tier; well
        # worth it for the recall lift.
        "top_k": 8,
        "max_context_chars": 6000,   # ~1,500 tokens
        # medium default 800 → 400: real RAG outputs average ~250 tokens. The
        # 800 budget was rarely hit; lowering it trims occasional rambling
        # tails and saves ~5% of total per-turn cost. Users on "detailed"
        # length still get the full budget.
        "max_tokens": {"short": 300, "medium": 400, "detailed": 1500},
    },
    "higher": {
        "top_k": 12,
        "max_context_chars": 12000,  # ~3,000 tokens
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
            # Resolve feature plan from last_paid_plan_id if set, otherwise
            # fall back to the user's current plan_id. This means a user who
            # bought "Pro" once retains Pro features even after their query
            # balance runs out — they just can't ask questions anymore.
            row = await conn.fetchrow(
                """SELECT p.id, p.name, p.query_limit, p.document_limit, p.project_limit,
                          p.max_file_size_mb, p.max_api_keys, p.max_scrape_pages,
                          p.rate_limit_per_min, p.allow_streaming, p.allow_handoff,
                          p.allow_export, p.allow_remove_branding, p.allow_custom_css,
                          p.allow_url_scraping, p.allow_agentic, p.analytics_level,
                          p.themes_available, p.support_level, p.price_usd_cents,
                          p.price_inr_paise,
                          COALESCE(p.queries_included, 0) AS queries_included,
                          COALESCE(p.is_one_time, TRUE) AS is_one_time,
                          COALESCE(p.max_agentic_tools_per_project, 0) AS max_agentic_tools_per_project,
                          COALESCE(p.max_agentic_calls_per_month, 0) AS max_agentic_calls_per_month
                   FROM subscriptions s
                   -- Read-time safety net for recurring subscriptions: every
                   -- successful charge (first + renewals) pushes
                   -- current_period_end forward, so if it has lapsed and no
                   -- renewal arrived, the paid plan is over — resolve features
                   -- against 'free'. The grace window absorbs webhook / dunning
                   -- lag so an in-flight renewal never downgrades a live payer.
                   -- NULL period_end (e.g. free tier) is left untouched. The
                   -- expiry worker + the dashboard endpoints also MATERIALIZE
                   -- this downgrade (see expire_lapsed_subscription) so the
                   -- stored row stays consistent for every other reader; this
                   -- CASE just guarantees correct gating in the window before
                   -- that write lands.
                   JOIN plans p ON p.id = CASE
                        WHEN s.current_period_end IS NOT NULL
                             AND s.current_period_end < now() - ($2::int * INTERVAL '1 day')
                             AND NOT s.is_unlimited
                             AND NOT s.custom_plan
                             AND NOT s.payg_enabled
                        THEN 'free'
                        ELSE COALESCE(s.last_paid_plan_id, s.plan_id)
                   END
                   WHERE s.user_id = $1""",
                user_id, _lapse_grace_days(),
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


async def get_query_balance(pool, user_id: UUID) -> dict:
    """Return the user's current query balance.

    Shape: ``{"remaining": int, "purchased": int, "used": int}``. Auto-creates
    a free-tier row (with the 25-query one-time grant) when none exists so
    first-time users aren't blocked.
    """
    _PAYG_DEFAULTS = {
        "is_unlimited": False, "payg_enabled": False, "payg_balance_paise": 0,
        "payg_rate_paise_per_query": 83, "payg_queries_used": 0,
        "payg_charged_paise": 0, "custom_plan": False, "custom_note": None,
    }
    _COLS = """remaining_queries, total_queries_purchased, total_queries_used,
               is_unlimited, payg_enabled, payg_balance_paise,
               payg_rate_paise_per_query, payg_queries_used, payg_charged_paise,
               custom_plan, custom_note"""
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_COLS} FROM subscriptions WHERE user_id = $1", user_id,
            )
            if not row:
                row = await conn.fetchrow(
                    f"""INSERT INTO subscriptions (user_id, plan_id, status, remaining_queries)
                        VALUES ($1, 'free', 'active', 25)
                        ON CONFLICT (user_id) DO NOTHING
                        RETURNING {_COLS}""",
                    user_id,
                )
        if not row:
            return {"remaining": 25, "purchased": 0, "used": 0, **_PAYG_DEFAULTS}
        return {
            "remaining": int(row["remaining_queries"]),
            "purchased": int(row["total_queries_purchased"]),
            "used": int(row["total_queries_used"]),
            "is_unlimited": bool(row["is_unlimited"]),
            "payg_enabled": bool(row["payg_enabled"]),
            "payg_balance_paise": int(row["payg_balance_paise"] or 0),
            "payg_rate_paise_per_query": int(row["payg_rate_paise_per_query"] or 83),
            "payg_queries_used": int(row["payg_queries_used"] or 0),
            "payg_charged_paise": int(row["payg_charged_paise"] or 0),
            "custom_plan": bool(row["custom_plan"]),
            "custom_note": row["custom_note"],
        }
    except Exception as e:
        logger.warning("get_query_balance: DB error for %s: %s", user_id, e)
        # Fail open so a transient DB blip doesn't lock everyone out. The
        # decrement still has to win the UPDATE so we never *over*-credit.
        return {"remaining": 1, "purchased": 0, "used": 0, **_PAYG_DEFAULTS}


def invalidate_plan_cache(user_id: UUID) -> None:
    """Remove a user's plan from the cache (call after subscription changes)."""
    _get_plan_cache().delete(str(user_id))


def _lapse_grace_days() -> int:
    """Grace period (days) after current_period_end before a lapsed paid
    subscription is treated as expired. Configurable; defaults to 3."""
    try:
        from server.config import get_settings
        return max(0, int(getattr(get_settings(), "subscription_lapse_grace_days", 3) or 0))
    except Exception:
        return 3


# Predicate shared by the single-user self-heal and the bulk sweep. A row is
# "lapsed" when it's a real paid tier (not free / not the top-up SKU), its
# billing period ended more than the grace window ago, and it isn't one of the
# admin-granted open-ended arrangements (unlimited / custom / pay-as-you-go).
# Rows already marked 'expired' are skipped so the UPDATE is a no-op once done.
_LAPSED_SUBSCRIPTION_PREDICATE = """
    plan_id NOT IN ('free', 'topup')
    AND current_period_end IS NOT NULL
    AND current_period_end < now() - ($1::int * INTERVAL '1 day')
    AND NOT is_unlimited
    AND NOT custom_plan
    AND NOT payg_enabled
    AND status <> 'expired'
"""

# Columns written when a subscription is expired. Downgrade to free, drop the
# gateway subscription ids (the mandate is no longer charging us), and forfeit
# the leftover cycle balance — same use-it-or-lose-it rule as a renewal reset,
# and it avoids the "Free plan with 900 queries" dashboard inconsistency that a
# plan_id-only downgrade would create. last_paid_plan_id is cleared so feature
# gating (get_plan_for_user's COALESCE) resolves to free; the full purchase
# history is still preserved in the transactions table.
#
# remaining_queries drops to the FREE PLAN'S OWN ALLOWANCE, not to 0. Zeroing it
# (the original behaviour) left a lapsed customer permanently unable to send a
# single query — strictly worse off than someone who never paid, since a fresh
# signup is seeded with plans.free.query_limit and there is no monthly free-tier
# replenish to ever restore it. Sourced from the plans table so it tracks the
# configured free tier instead of hard-coding 25; COALESCE guards the row being
# absent. Serving is gated on `remaining_queries > 0` alone (see
# increment_query_usage) — `status` stays 'expired' for reporting and to keep
# the sweep idempotent.
_EXPIRE_SET_CLAUSE = """
    SET plan_id = 'free',
        last_paid_plan_id = NULL,
        status = 'expired',
        remaining_queries = COALESCE(
            (SELECT query_limit FROM plans WHERE id = 'free'), 25
        ),
        razorpay_subscription_id = NULL,
        stripe_subscription_id = NULL,
        updated_at = now()
"""


async def expire_lapsed_subscription(pool, user_id: UUID) -> bool:
    """Self-heal one user: if their paid billing period lapsed past the grace
    window without a renewal, materialize the downgrade to free.

    Idempotent (the ``status <> 'expired'`` guard makes a repeat call a no-op)
    and safe to call on the read path — non-lapsed users match zero rows. Call
    this from the dashboard endpoints so the very next page load reflects the
    real state; the hourly sweep covers users who never open the dashboard.
    Returns True when a row was actually expired.
    """
    grace = _lapse_grace_days()
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                f"""UPDATE subscriptions
                    {_EXPIRE_SET_CLAUSE}
                    WHERE user_id = $2
                      AND ({_LAPSED_SUBSCRIPTION_PREDICATE})
                    RETURNING user_id""",
                grace, user_id,
            )
    except Exception as e:
        logger.warning("expire_lapsed_subscription: failed for %s: %s", user_id, e)
        return False
    if row is not None:
        invalidate_plan_cache(user_id)
        logger.info("expire_lapsed_subscription: downgraded %s to free (billing period lapsed)", user_id)
        return True
    return False


async def expire_all_lapsed_subscriptions(pool) -> int:
    """Bulk sweep: downgrade every paid subscription whose billing period has
    lapsed past the grace window. Runs from the hourly retention worker so
    subscriptions expire even for users who never revisit the dashboard.

    Returns the number of rows expired. Invalidates each affected user's plan
    cache so a freshly-expired account doesn't serve a stale paid plan.
    """
    grace = _lapse_grace_days()
    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                f"""UPDATE subscriptions
                    {_EXPIRE_SET_CLAUSE}
                    WHERE ({_LAPSED_SUBSCRIPTION_PREDICATE})
                    RETURNING user_id""",
                grace,
            )
    except Exception as e:
        logger.warning("expire_all_lapsed_subscriptions: sweep failed: %s", e)
        return 0
    for r in rows:
        invalidate_plan_cache(r["user_id"])
    if rows:
        logger.info(
            "expire_all_lapsed_subscriptions: downgraded %d lapsed subscription(s) to free", len(rows)
        )
    return len(rows)


async def _has_unlimited_access(pool, user_id: UUID) -> bool:
    """True when this user is exempt from the query-pack quota.

    Currently keyed off ``users.is_admin``. Admins get unlimited widget +
    dashboard queries on their own projects — useful for ops accounts and
    in-house test projects that shouldn't deplete. Fail-open on DB error
    (return False) so a transient blip can't accidentally grant unlimited
    access.
    """
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow("SELECT is_admin FROM users WHERE id = $1", user_id)
        return bool(row and row["is_admin"])
    except Exception as e:
        logger.warning("_has_unlimited_access: DB error for %s: %s", user_id, e)
        return False


async def is_quota_exhausted(pool, user_id: UUID) -> bool:
    """Soft variant of ``check_query_limit`` — returns True/False instead of raising.

    Used by the widget endpoints so the chatbot can return a static
    "Support is currently unavailable" reply (and the widget can flip to an
    "Offline" indicator) without surfacing an HTTP 402 to the visitor.

    Mirrors ``check_query_limit``'s read but skips the side-effects
    (notification fan-out, free-tier auto-seed). Fail-open on DB error.

    NOTE: intentionally does NOT honor ``MOCK_BILLING``. The widget is the
    customer-facing surface — the 15-query limit must be enforced even in
    dev so operators can verify the offline state works. The dashboard-test
    "Test Agent" bypass goes through ``is_test_mode`` at the route level
    instead, which is what we actually want.

    Admin bypass: users flagged ``is_admin = TRUE`` are never exhausted.
    """
    if await _has_unlimited_access(pool, user_id):
        return False
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """SELECT remaining_queries, is_unlimited, payg_enabled,
                          payg_balance_paise, payg_rate_paise_per_query
                   FROM subscriptions WHERE user_id = $1""",
                user_id,
            )
    except Exception as e:
        logger.warning("is_quota_exhausted: DB error for %s: %s", user_id, e)
        return False
    if not row:
        # No subscription row yet — first widget hit will seed it via
        # check_query_limit downstream, so treat as not exhausted.
        return False
    if bool(row["is_unlimited"]):
        return False
    if bool(row["payg_enabled"]):
        # Exhausted only when the prepaid wallet can't fund one more query.
        return int(row["payg_balance_paise"] or 0) < max(1, int(row["payg_rate_paise_per_query"] or 83))
    return int(row["remaining_queries"]) <= 0


# Static reply emitted when the project owner's quota is exhausted. Kept
# short and operator-neutral so it works for any deployment.
QUOTA_EXHAUSTED_MESSAGE = (
    "Support is currently unavailable. Please try again later or contact us directly."
)


async def check_query_limit(pool, user_id: UUID) -> None:
    """Raise HTTP 402 if the user has 0 queries remaining (admins exempt).

    On the query-pack model queries are a lifetime balance: ``remaining_queries``
    on the user's subscriptions row. We auto-create a row with the 25-query
    free-tier grant on first call so new signups can ask 25 things before
    being asked to pay.

    Admin bypass: users flagged ``is_admin = TRUE`` are never rejected. The
    short-circuit is here (not later) so admin accounts also skip the
    threshold-notification fan-out, which would otherwise spam the bell for
    an account that can't actually run out.
    """
    if _MOCK_BILLING:
        return
    if await _has_unlimited_access(pool, user_id):
        return
    purchased = 0
    is_unlimited = False
    payg_enabled = False
    payg_balance = 0
    payg_rate = 83
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """SELECT remaining_queries, total_queries_purchased,
                          is_unlimited, payg_enabled, payg_balance_paise,
                          payg_rate_paise_per_query
                   FROM subscriptions WHERE user_id = $1""",
                user_id,
            )
            if not row:
                # First-time user — seed with the free-tier one-time grant.
                await conn.execute(
                    """INSERT INTO subscriptions (user_id, plan_id, status, remaining_queries)
                       VALUES ($1, 'free', 'active', 25)
                       ON CONFLICT (user_id) DO NOTHING""",
                    user_id,
                )
                remaining = 25
            else:
                remaining = int(row["remaining_queries"])
                purchased = int(row["total_queries_purchased"] or 0)
                is_unlimited = bool(row["is_unlimited"])
                payg_enabled = bool(row["payg_enabled"])
                payg_balance = int(row["payg_balance_paise"] or 0)
                payg_rate = int(row["payg_rate_paise_per_query"] or 83)
    except Exception as e:
        # Fail open on transient DB error so a Postgres hiccup doesn't 402
        # every user. The decrement step is what guarantees we never go
        # negative even on a race.
        logger.warning("check_query_limit: DB error for %s: %s", user_id, e)
        return

    # Admin-granted unlimited plan: never blocked, no threshold spam.
    if is_unlimited:
        return

    # Pay-as-you-go: gate on the prepaid wallet, not a query count. Blocked
    # only when the balance can't cover one more query at the user's rate.
    if payg_enabled:
        if payg_balance < max(1, payg_rate):
            try:
                from server.notifications import create_notification
                await create_notification(
                    pool, user_id=user_id, category="limits", severity="error",
                    title="Pay-as-you-go balance empty",
                    description="Top up your pay-as-you-go balance to keep your bot running.",
                    link="/app/pricing",
                    metadata={"payg_balance_paise": payg_balance},
                    dedupe_key=f"limits:payg-empty:{user_id}",
                )
            except Exception:
                logger.exception("check_query_limit: payg-empty notification failed")
            raise HTTPException(
                status_code=402,
                detail={
                    "detail": "Your pay-as-you-go balance is empty. Top up to continue.",
                    "payg_balance_paise": payg_balance,
                    "upgrade_url": "/app/pricing",
                    "current_plan": "payg",
                },
            )
        return

    # Fire a low-balance threshold notification before raising. We notify at
    # ~80% used; for the free tier (25 queries) that's when remaining drops to
    # 5 or less. Wrapped in try/except so this never blocks the actual check.
    try:
        baseline = purchased if purchased > 0 else 25
        used = max(0, baseline - remaining)
        if baseline > 0 and remaining > 0 and (used / baseline) >= 0.8:
            from server.notifications import create_notification
            await create_notification(
                pool,
                user_id=user_id,
                category="limits",
                severity="warning",
                title="You're running low on queries",
                description=(
                    f"You've used {used} of your {baseline} queries "
                    f"({remaining} remaining). Top up to keep your bot running."
                ),
                link="/app/pricing",
                metadata={"remaining": remaining, "baseline": baseline},
                dedupe_key=f"limits:threshold-80:{user_id}",
            )
    except Exception:
        logger.exception("check_query_limit: threshold notification failed")

    if remaining <= 0:
        plan = await get_plan_for_user(pool, user_id)
        plan_id = plan.get("id", "free")
        try:
            from server.notifications import create_notification
            await create_notification(
                pool,
                user_id=user_id,
                category="limits",
                severity="error",
                title="You've hit your message limit",
                description="Upgrade your plan or buy a query pack to continue.",
                link="/app/pricing",
                metadata={"remaining": 0, "current_plan": plan_id},
                dedupe_key=f"limits:exhausted:{user_id}",
            )
        except Exception:
            logger.exception("check_query_limit: exhausted notification failed")
        raise HTTPException(
            status_code=402,
            detail={
                "detail": "You've used all your queries. Top up to continue.",
                "remaining": 0,
                "upgrade_url": "/app/pricing",
                "current_plan": plan_id,
            },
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
        # Gate on the plan id (stable) rather than the display name.
        if (plan.get("id") or "free").lower() != _GPT5_REQUIRED_PLAN:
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
    """Atomically debit 1 query from the user's balance.

    Uses a guarded UPDATE so we never go negative even under concurrent
    requests. Also bumps the analytics counter in ``usage_tracking`` so
    existing dashboards keep working.

    Admin bypass: users flagged ``is_admin = TRUE`` keep their balance
    untouched so the dashboard isn't constantly showing them "queries used".
    Analytics rows still get written so the admin can see their own usage.
    """
    if await _has_unlimited_access(pool, user_id):
        # Still mirror to usage_tracking so the admin's own analytics
        # dashboards show real activity — they just don't pay for it.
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
            logger.debug("increment_query_usage(admin): analytics mirror failed for %s: %s", user_id, e)
        return
    month = _current_month()
    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                # Read the billing mode under a row lock so the right ledger is
                # debited atomically (unlimited / pay-as-you-go / standard).
                mode = await conn.fetchrow(
                    """SELECT is_unlimited, payg_enabled, payg_rate_paise_per_query
                       FROM subscriptions WHERE user_id = $1 FOR UPDATE""",
                    user_id,
                )
                if mode and bool(mode["is_unlimited"]):
                    # Unlimited: count usage, debit nothing.
                    await conn.execute(
                        """UPDATE subscriptions
                              SET total_queries_used = total_queries_used + 1, updated_at = now()
                            WHERE user_id = $1""",
                        user_id,
                    )
                elif mode and bool(mode["payg_enabled"]):
                    # Pay-as-you-go: deduct the per-query rate from the prepaid
                    # wallet (guarded so it never goes negative) and accrue spend.
                    rate = int(mode["payg_rate_paise_per_query"] or 83)
                    updated = await conn.fetchval(
                        """UPDATE subscriptions
                              SET payg_balance_paise = payg_balance_paise - $2,
                                  payg_queries_used = payg_queries_used + 1,
                                  payg_charged_paise = payg_charged_paise + $2,
                                  total_queries_used = total_queries_used + 1,
                                  updated_at = now()
                            WHERE user_id = $1 AND payg_balance_paise >= $2
                           RETURNING payg_balance_paise""",
                        user_id, rate,
                    )
                    if updated is None:
                        logger.info("increment_query_usage: user %s PAYG wallet can't cover a query", user_id)
                else:
                    # Standard balance debit (guarded so we never go negative).
                    updated = await conn.fetchval(
                        """UPDATE subscriptions
                              SET remaining_queries = remaining_queries - 1,
                                  total_queries_used = total_queries_used + 1,
                                  updated_at = now()
                            WHERE user_id = $1 AND remaining_queries > 0
                           RETURNING remaining_queries""",
                        user_id,
                    )
                    if updated is None:
                        logger.info("increment_query_usage: user %s has no balance to debit", user_id)

                # Mirror to usage_tracking for analytics continuity.
                await conn.execute(
                    """INSERT INTO usage_tracking (user_id, month, query_count, document_count)
                       VALUES ($1, $2, 1, 0)
                       ON CONFLICT (user_id, month) DO UPDATE
                       SET query_count = usage_tracking.query_count + 1""",
                    user_id, month,
                )
    except Exception as e:
        logger.warning("increment_query_usage: failed for %s: %s", user_id, e)


async def credit_payg_wallet(pool, user_id: UUID, paise: int) -> None:
    """Add a successful pay-as-you-go top-up to the prepaid wallet balance."""
    if paise <= 0:
        return
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO subscriptions (user_id, plan_id, status, payg_balance_paise)
                   VALUES ($1, 'free', 'active', $2)
                   ON CONFLICT (user_id) DO UPDATE SET
                       payg_balance_paise = subscriptions.payg_balance_paise + EXCLUDED.payg_balance_paise,
                       updated_at = now()""",
                user_id, int(paise),
            )
        invalidate_plan_cache(user_id)
    except Exception as e:
        logger.error("credit_payg_wallet: failed to credit %d paise to %s: %s", paise, user_id, e)
        raise


async def apply_plan_override(
    pool,
    user_id: UUID,
    *,
    is_unlimited: bool | None = None,
    set_queries: int | None = None,
    custom_monthly_inr_paise: int | None = None,
    custom_note: str | None = None,
    payg_enabled: bool | None = None,
    payg_rate_paise_per_query: int | None = None,
) -> None:
    """Admin: apply real per-user plan changes, reflected immediately.

    Any provided field is written to the user's subscription row; the row is
    flagged ``custom_plan = TRUE``. Only the fields passed are touched, so the
    admin can grant unlimited, set an exact query count, set a custom price,
    and/or switch the user to pay-as-you-go in one call. Setting ``set_queries``
    writes ``remaining_queries`` directly (e.g. 100000), so it takes effect on
    the very next query.
    """
    sets: list[str] = []
    args: list = [user_id]

    def add(col: str, val) -> None:
        args.append(val)
        sets.append(f"{col} = ${len(args)}")

    if is_unlimited is not None:
        add("is_unlimited", bool(is_unlimited))
    if set_queries is not None:
        add("remaining_queries", max(0, int(set_queries)))
    if custom_monthly_inr_paise is not None:
        add("custom_monthly_inr_paise", int(custom_monthly_inr_paise))
    if custom_note is not None:
        add("custom_note", custom_note)
    if payg_enabled is not None:
        add("payg_enabled", bool(payg_enabled))
    if payg_rate_paise_per_query is not None:
        add("payg_rate_paise_per_query", max(1, int(payg_rate_paise_per_query)))

    if not sets:
        return
    sets.append("custom_plan = TRUE")
    sets.append("updated_at = now()")
    sql = f"UPDATE subscriptions SET {', '.join(sets)} WHERE user_id = $1"
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO subscriptions (user_id, plan_id, status, remaining_queries)
                   VALUES ($1, 'free', 'active', 25) ON CONFLICT (user_id) DO NOTHING""",
                user_id,
            )
            await conn.execute(sql, *args)
        invalidate_plan_cache(user_id)
    except Exception as e:
        logger.error("apply_plan_override: failed for %s: %s", user_id, e)
        raise


async def credit_queries(
    pool,
    user_id: UUID,
    queries: int,
    plan_id: str,
) -> None:
    """Add ``queries`` to the user's balance after a successful purchase.

    Called from the payment webhook. ``plan_id`` becomes both the user's
    current plan and (if it's higher-priced than what they had) their
    ``last_paid_plan_id`` for feature gating.
    """
    if queries <= 0:
        return
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO subscriptions (
                       user_id, plan_id, status, remaining_queries,
                       total_queries_purchased, last_paid_plan_id, updated_at
                   ) VALUES ($1, $2, 'active', $3, $3, $2, now())
                   ON CONFLICT (user_id) DO UPDATE SET
                       remaining_queries = subscriptions.remaining_queries + EXCLUDED.remaining_queries,
                       total_queries_purchased = subscriptions.total_queries_purchased + EXCLUDED.remaining_queries,
                       plan_id = EXCLUDED.plan_id,
                       last_paid_plan_id = (
                           SELECT id FROM plans
                            WHERE id IN (subscriptions.last_paid_plan_id, EXCLUDED.plan_id)
                            ORDER BY price_usd_cents DESC LIMIT 1
                       ),
                       status = 'active',
                       updated_at = now()""",
                user_id, plan_id, queries,
            )
        invalidate_plan_cache(user_id)
    except Exception as e:
        logger.error("credit_queries: failed to credit %d queries to %s: %s", queries, user_id, e)
        raise


async def credit_topup(pool, user_id: UUID, queries: int) -> None:
    """Add top-up queries to the balance WITHOUT changing the user's plan.

    Top-ups are a paid-only add-on: they bump ``remaining_queries`` (and the
    lifetime ``total_queries_purchased`` counter) but leave ``plan_id`` /
    ``last_paid_plan_id`` untouched so the user stays on their subscription
    tier. Because the monthly reset (``activate_subscription``) SETs the
    balance, these extra queries expire at the next renewal by design.
    """
    if queries <= 0:
        return
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """UPDATE subscriptions
                      SET remaining_queries = remaining_queries + $2,
                          total_queries_purchased = total_queries_purchased + $2,
                          updated_at = now()
                    WHERE user_id = $1""",
                user_id, queries,
            )
        invalidate_plan_cache(user_id)
    except Exception as e:
        logger.error("credit_topup: failed to add %d queries to %s: %s", queries, user_id, e)
        raise


async def activate_subscription(
    pool,
    user_id: UUID,
    plan_id: str,
    queries: int,
    *,
    period_start=None,
    period_end=None,
    stripe_subscription_id: str | None = None,
) -> None:
    """Activate or renew a monthly subscription — RESETS the query balance.

    Called from the Stripe ``invoice.paid`` webhook for both the first payment
    (``subscription_create``) and every renewal (``subscription_cycle``).

    Quota is **reset** (``remaining_queries = queries``), not incremented:
    unused queries from the previous cycle — including any top-ups — are
    forfeited (use-it-or-lose-it, as designed). ``plan_id`` and
    ``last_paid_plan_id`` are set to the subscribed tier so feature gating
    unlocks immediately. ``total_queries_purchased`` accumulates the granted
    quota each cycle for lifetime reporting.
    """
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO subscriptions (
                       user_id, plan_id, status, remaining_queries,
                       total_queries_purchased, last_paid_plan_id,
                       stripe_subscription_id, current_period_start,
                       current_period_end, updated_at
                   ) VALUES ($1, $2, 'active', $3, $3, $2, $4, $5, $6, now())
                   ON CONFLICT (user_id) DO UPDATE SET
                       remaining_queries = EXCLUDED.remaining_queries,
                       total_queries_purchased =
                           subscriptions.total_queries_purchased + EXCLUDED.remaining_queries,
                       plan_id = EXCLUDED.plan_id,
                       last_paid_plan_id = EXCLUDED.plan_id,
                       stripe_subscription_id = EXCLUDED.stripe_subscription_id,
                       current_period_start = EXCLUDED.current_period_start,
                       current_period_end = EXCLUDED.current_period_end,
                       status = 'active',
                       updated_at = now()""",
                user_id, plan_id, max(0, int(queries)),
                stripe_subscription_id, period_start, period_end,
            )
        invalidate_plan_cache(user_id)
    except Exception as e:
        logger.error("activate_subscription: failed for %s plan=%s: %s", user_id, plan_id, e)
        raise


async def cancel_subscription(pool, user_id: UUID) -> None:
    """Stop auto-renewal but KEEP the access the user already paid for.

    Critical: a cancellation can arrive mid-period. Razorpay fires
    ``subscription.cancelled`` as soon as the recurring mandate ends — for
    example when a UPI Autopay mandate fails to register, the customer is
    charged the first cycle but the subscription is cancelled minutes later.
    The user still paid for this month and still holds a query balance, so
    downgrading them to free here is wrong: it produced the "Free plan with
    1000 queries" inconsistency on the dashboard.

    We therefore only mark the subscription canceled (no more renewals) and
    detach the gateway subscription ids. ``plan_id`` / ``last_paid_plan_id``
    and the remaining balance are preserved, so the dashboard keeps showing
    the tier the user paid for. When the balance is exhausted,
    ``check_query_limit`` paywalls them and they are effectively back on free.
    """
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """UPDATE subscriptions
                      SET status = 'canceled',
                          stripe_subscription_id = NULL,
                          razorpay_subscription_id = NULL,
                          updated_at = now()
                    WHERE user_id = $1""",
                user_id,
            )
        invalidate_plan_cache(user_id)
    except Exception as e:
        logger.error("cancel_subscription: failed for %s: %s", user_id, e)
        raise


async def mark_subscription_past_due(pool, user_id: UUID) -> None:
    """Flag a subscription as past_due after a failed renewal payment.

    Doesn't touch the balance — Stripe retries the invoice (dunning); we just
    surface the state so the dashboard can warn the user. A later successful
    ``invoice.paid`` flips it back to 'active' via ``activate_subscription``.
    """
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """UPDATE subscriptions SET status = 'past_due', updated_at = now()
                   WHERE user_id = $1""",
                user_id,
            )
        invalidate_plan_cache(user_id)
    except Exception as e:
        logger.warning("mark_subscription_past_due: failed for %s: %s", user_id, e)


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
