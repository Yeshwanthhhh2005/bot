"""
Billing endpoints — monthly subscriptions + paid-only top-ups (migration 023).

Pricing model:
    Free      $0      25 queries   one-time (no reset; subscribe when depleted)
    Starter   $5/mo   1,000        monthly subscription
    Basic     $10/mo  2,500        monthly subscription
    Standard  $20/mo  6,000        monthly subscription
    Pro       $40/mo  15,000       monthly subscription
    Business  $80/mo  40,000       monthly subscription
    Top-up    $1      100          add-on, paid subscribers only

Quota RESETS to the plan amount on each renewal (use-it-or-lose-it). Top-up
queries share the balance and so expire at the next renewal.

Payment gateway — Razorpay (INR only, currently the sole live gateway):
    * Monthly plans  → Razorpay Subscriptions (UPI Autopay / card e-mandate).
      ``subscription.charged`` resets the quota on the first charge and every
      renewal.
    * Top-ups        → Razorpay Orders (one-time). ``payment.captured`` (or the
      synchronous /verify call) credits the 100 queries.
    Razorpay's checkout modal exposes UPI (PhonePe/GPay/etc.), cards,
    netbanking and wallets, so there's no separate PhonePe path.

    Stripe + PhonePe code below is retained but DORMANT (guarded by their
    config keys, which are unset) for when global/USD support is re-added.

Endpoints (live):
    GET  /api/billing/plans              — public; active plans + top-up + ₹ pricing + key_id
    GET  /api/billing/balance            — current user's remaining queries
    GET  /api/billing/usage              — full plan + balance + feature flags
    GET  /api/billing/subscription       — current plan / status / period end / topup eligibility
    GET  /api/billing/transactions       — current user's purchase history
    POST /api/billing/checkout/razorpay  — start a monthly subscription (returns subscription_id)
    POST /api/billing/topup              — buy a 100-query top-up (paid users only; returns order_id)
    POST /api/billing/razorpay/verify    — verify checkout signature + credit (defence in depth)
    POST /api/webhooks/razorpay          — Razorpay webhook (X-Razorpay-Signature verified)
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from server.auth import TokenData, get_current_user
from server.config import get_settings
from server.currency import (
    CurrencyInfo,
    convert_usd_cents,
    country_from_legacy_region,
    currency_for_country,
    currency_info,
    format_price,
)
from server.database import get_pool
from server.geo import resolve_country
from server.phonepe import (
    PhonePeError,
    decode_callback_payload,
    fetch_status,
    initiate_payment,
    verify_callback_signature,
)
from server import razorpay_client
from server.razorpay_client import RazorpayError
from server.usage import (
    activate_subscription,
    cancel_subscription,
    credit_payg_wallet,
    credit_queries,
    credit_topup,
    expire_lapsed_subscription,
    get_plan_for_user,
    get_query_balance,
    mark_subscription_past_due,
)

# Plan id of the top-up add-on SKU (seeded by migration 023).
TOPUP_PLAN_ID = "topup"
# How close to renewal we still allow a top-up. Top-ups expire at the reset,
# so buying one in the last few days is poor value — the UI hides the button
# and the API rejects it. Kept in one place so FE/BE stay in sync.
TOPUP_MIN_DAYS_BEFORE_RENEWAL = 5

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/billing", tags=["billing"])
webhook_router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


# ── helpers ────────────────────────────────────────────────────────────────────

def _get_stripe():
    import stripe
    settings = get_settings()
    if not settings.stripe_secret_key:
        raise HTTPException(503, detail="Stripe not configured")
    stripe.api_key = settings.stripe_secret_key
    return stripe


def _base_url_from(request: Request) -> str:
    """Resolve the public base URL — settings override if set."""
    s = get_settings()
    if s.public_base_url:
        return s.public_base_url.rstrip("/")
    return str(request.base_url).rstrip("/")


async def _get_or_create_subscription(pool, user_id: UUID):
    """Return the subscription row; auto-create a free entry on first touch."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT s.*, p.name AS plan_name, p.queries_included,
                      p.price_usd_cents, p.price_inr_paise
               FROM subscriptions s JOIN plans p ON p.id = s.plan_id
               WHERE s.user_id = $1""",
            user_id,
        )
        if not row:
            await conn.execute(
                """INSERT INTO subscriptions (user_id, plan_id, status, remaining_queries)
                   VALUES ($1, 'free', 'active', 25)
                   ON CONFLICT (user_id) DO NOTHING""",
                user_id,
            )
            row = await conn.fetchrow(
                """SELECT s.*, p.name AS plan_name, p.queries_included
                   FROM subscriptions s JOIN plans p ON p.id = s.plan_id
                   WHERE s.user_id = $1""",
                user_id,
            )
    return row


async def _fetch_plan(pool, plan_id: str) -> dict | None:
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT id, name, queries_included, price_usd_cents, price_inr_paise,
                      stripe_price_id_usd, stripe_price_id_inr, is_one_time, is_addon,
                      razorpay_plan_id, razorpay_plan_amount_paise,
                      discount_percent, discount_label, discount_until
               FROM plans WHERE id = $1 AND active = TRUE""",
            plan_id,
        )
    return dict(row) if row else None


async def _record_transaction(
    pool,
    *,
    user_id: UUID,
    plan: dict,
    amount: int,
    currency: str,
    gateway: str,
    payment_id: str,
    status: str = "pending",
    queries_added: int | None = None,
) -> str | None:
    """Insert a transactions row idempotently.

    Returns the transaction id when newly inserted, ``None`` when the
    (gateway, payment_id) pair already exists — that's our idempotency
    guarantee. Callers MUST treat ``None`` as "webhook already processed,
    do nothing." ``queries_added`` defaults to the plan's bundle size but can
    be overridden (a PAYG wallet top-up adds money, not a fixed query count).
    """
    qa = queries_added if queries_added is not None else int(plan["queries_included"])
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """INSERT INTO transactions (
                    user_id, plan_id, plan_name, amount_paid, currency,
                    queries_added, payment_gateway, payment_id, status
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                ON CONFLICT (payment_gateway, payment_id) DO NOTHING
                RETURNING id""",
                user_id, plan["id"], plan["name"], amount, currency,
                int(qa), gateway, payment_id, status,
            )
        return str(row["id"]) if row else None
    except Exception as e:
        logger.exception("record_transaction failed: %s", e)
        raise


async def _settle_transaction(
    pool,
    *,
    gateway: str,
    payment_id: str,
    status: Literal["success", "failed", "refunded"],
    error: str | None = None,
) -> dict | None:
    """Mark a pending transaction as settled and return the row.

    If the row is already in the target ``status`` (i.e. webhook fired
    twice), returns ``None`` so the caller knows not to re-credit queries.
    """
    async with pool.acquire() as conn:
        async with conn.transaction():
            # Lock the row to serialize concurrent webhook deliveries.
            existing = await conn.fetchrow(
                """SELECT id, user_id, plan_id, queries_added, amount_paid, status
                   FROM transactions
                   WHERE payment_gateway = $1 AND payment_id = $2
                   FOR UPDATE""",
                gateway, payment_id,
            )
            if not existing:
                logger.warning(
                    "settle_transaction: no pending row for %s/%s — webhook may have fired before checkout returned",
                    gateway, payment_id,
                )
                return None
            if existing["status"] == status:
                # Idempotent — already settled with this status.
                return None
            await conn.execute(
                """UPDATE transactions SET status = $1, error = $2, updated_at = now()
                   WHERE id = $3""",
                status, error, existing["id"],
            )
    return dict(existing)


# ── /plans (public) ───────────────────────────────────────────────────────────

def _disc_pct(plan: dict) -> int:
    """Clamp the admin-set discount percent for a plan to 0–100, and treat it as
    0 once the optional ``discount_until`` date has passed (auto-expiry). This is
    the single gate, so expiry applies to charges and the public display alike."""
    from datetime import date, datetime
    until = plan.get("discount_until")
    if until is not None:
        d = until.date() if isinstance(until, datetime) else until
        if isinstance(d, date) and d < date.today():
            return 0  # discount window has ended
    try:
        return min(max(int(plan.get("discount_percent") or 0), 0), 100)
    except (TypeError, ValueError):
        return 0


def _discounted(amount_minor: int, plan: dict) -> int:
    """Apply the plan's admin-set discount to a minor-unit amount (paise/cents).

    This is the single chokepoint for discounts: every place that turns a plan
    into a charge runs the raw price through here, so a discount set in
    Admin → Pricing flows to Razorpay, Stripe and the public price display alike.
    """
    pct = _disc_pct(plan)
    amount_minor = int(amount_minor or 0)
    if pct <= 0 or amount_minor <= 0:
        return amount_minor
    return int(round(amount_minor * (100 - pct) / 100.0))


def _plan_pricing(plan_row: dict, currency: CurrencyInfo) -> tuple[int, str, float]:
    """Return (amount_in_minor_units, display_string, amount_in_major_units) for a plan in *currency*.

    INR uses the explicit ``price_inr_paise`` column so we charge a clean rupee
    figure (no fractional paise after FX rounding). Every other currency is
    converted from the canonical USD price. The plan's discount is applied last,
    so the returned amount is what the customer actually pays.
    """
    if currency.has_native_price and currency.code == "inr":
        amount_minor = int(plan_row["price_inr_paise"] or 0)
    else:
        amount_minor = convert_usd_cents(int(plan_row["price_usd_cents"] or 0), currency)
    amount_minor = _discounted(amount_minor, plan_row)
    return amount_minor, format_price(amount_minor, currency), amount_minor / 100


@router.get("/region")
async def detect_region(request: Request) -> dict:
    """Detect the caller's billing region from their IP.

    Used by the frontend on page load to decide which currency to display.
    Result should be cached client-side for the session — re-detecting mid-
    session is what causes the "currency switched at checkout" bug.

    The response shape is intentionally flat so the frontend can persist it
    in sessionStorage without re-shaping.
    """
    country = await resolve_country(request)
    # Razorpay is INR-only and the sole live gateway, so we always quote ₹.
    currency = currency_info("inr")
    return {
        "country": country,            # may be None when geo couldn't resolve
        "currency": currency.code,
        "currency_symbol": currency.symbol,
        "gateway": "razorpay",
        "supports_upi": True,
        "detected_from": (
            "header" if (request.headers.get("cf-ipcountry")
                         or request.headers.get("x-vercel-ip-country")) else "ip"
        ),
    }


@router.get("/plans")
async def list_plans(
    request: Request,
    country: str | None = Query(
        default=None,
        description="ISO-3166 alpha-2 country code. When omitted, derived from request IP.",
        max_length=2,
    ),
    region: str | None = Query(
        default=None,
        description="DEPRECATED — use ``country`` instead. 'in' → IN, anything else → US.",
    ),
) -> dict:
    """Return the active subscription tiers + top-up, priced in INR.

    Razorpay is the only live gateway and is INR-only, so every caller is
    quoted in ₹ regardless of detected country. (USD/multi-currency returns
    with Stripe.) ``country`` is still resolved for display/analytics.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    explicit_country = (country or country_from_legacy_region(region) or "").strip().upper() or None
    detected_country = explicit_country or await resolve_country(request)
    # INR-only while Razorpay is the sole gateway.
    currency = currency_info("inr")
    gateway = "razorpay"

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, name, query_limit, queries_included, document_limit,
                      project_limit, max_file_size_mb, max_api_keys, max_scrape_pages,
                      rate_limit_per_min, allow_streaming, allow_handoff, allow_export,
                      allow_remove_branding, allow_custom_css, allow_url_scraping,
                      allow_agentic, analytics_level, themes_available, support_level,
                      price_usd_cents, price_inr_paise, discount_percent, discount_label,
                      discount_until, is_one_time, is_addon, sort_order
               FROM plans WHERE active = TRUE ORDER BY sort_order"""
        )

    # Split the subscription tiers from the top-up add-on. The add-on is
    # surfaced as a separate `topup` object so the frontend can render its
    # "buy more queries" button without it appearing as a pricing column.
    topup_out = None
    plans_out = []
    for r in rows:
        if r["is_addon"]:
            _minor, t_display, t_val = _plan_pricing(dict(r), currency)
            topup_out = {
                "id": r["id"],
                "name": r["name"],
                "price": t_val,
                "price_display": t_display,
                "queries": int(r["queries_included"]),
            }
            continue
        _amount_minor, price_display, price_val = _plan_pricing(dict(r), currency)
        _disc = _disc_pct(dict(r))
        _orig_minor = int(r["price_inr_paise"] or 0)
        plans_out.append({
            "id": r["id"],
            "name": r["name"],
            "price": price_val,
            "price_display": price_display,
            "discount_percent": _disc,
            "discount_label": r["discount_label"] if _disc > 0 else None,
            "original_price": _orig_minor / 100 if _disc > 0 else None,
            "original_price_display": format_price(_orig_minor, currency) if _disc > 0 else None,
            "period": "one-time" if r["is_one_time"] else "month",
            "queries_included": int(r["queries_included"]),
            "query_limit": int(r["query_limit"]),
            "document_limit": int(r["document_limit"]),
            "project_limit": int(r["project_limit"]),
            "max_file_size_mb": int(r["max_file_size_mb"]),
            "features": {
                "streaming": r["allow_streaming"],
                "handoff": r["allow_handoff"],
                "export": r["allow_export"],
                "remove_branding": r["allow_remove_branding"],
                "url_scraping": r["allow_url_scraping"],
                "agentic": r["allow_agentic"],
                "api_keys": int(r["max_api_keys"]),
                "themes": r["themes_available"],
                "support": r["support_level"],
                "rate_limit_per_min": int(r["rate_limit_per_min"]),
                "max_scrape_pages": int(r["max_scrape_pages"]),
            },
        })

    return {
        # 'region' kept for back-compat with old clients still reading the field.
        # New clients should use 'country' / 'currency' / 'gateway' directly.
        "region": "in" if currency.code == "inr" else "global",
        "country": detected_country,
        "currency": currency.code,
        "currency_symbol": currency.symbol,
        "gateway": gateway,
        "razorpay_key_id": razorpay_client.public_key_id(),
        "plans": plans_out,
        "topup": topup_out,
        # Razorpay checkout exposes UPI (PhonePe/GPay), cards, netbanking, wallets.
        "supports_upi": True,
    }


# ── /balance + /usage ──────────────────────────────────────────────────────────

@router.get("/balance")
async def get_balance(current_user: TokenData = Depends(get_current_user)) -> dict:
    """Return the lightweight balance payload (used by the chat-input counter)."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    balance = await get_query_balance(pool, current_user.user_id)
    return balance


@router.get("/usage")
async def get_usage(current_user: TokenData = Depends(get_current_user)) -> dict:
    """Full usage payload: balance + features + plan."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    # Self-heal a lapsed subscription before reading, so status / balance /
    # feature flags below all reflect the downgrade in the same response.
    await expire_lapsed_subscription(pool, current_user.user_id)
    sub_row = await _get_or_create_subscription(pool, current_user.user_id)
    plan = await get_plan_for_user(pool, current_user.user_id)
    balance = await get_query_balance(pool, current_user.user_id)

    remaining = balance["remaining"]
    purchased = balance["purchased"]
    used = balance["used"]
    # Per-cycle quota: the plan's monthly allowance (or the free 25-query grant).
    bundle_total = int(plan.get("queries_included") or 25)
    # How much of the current cycle's quota is consumed (clamped; top-ups can
    # push remaining above the base quota, which reads as 0% used).
    used_this_cycle = max(0, bundle_total - remaining)

    return {
        "plan": plan.get("id", "free"),
        "plan_name": plan.get("name", "Free"),
        "status": sub_row["status"] if sub_row else "active",
        "queries": {
            "remaining": remaining,
            "purchased": purchased,
            "used": used,
            "current_bundle": bundle_total,
        },
        # Kept for backwards compatibility with the existing /usage consumers.
        "usage": {
            "queries": {
                "used": used_this_cycle,
                "limit": bundle_total,
                "remaining": remaining,
                "percent": 0.0 if bundle_total == 0 else round(
                    used_this_cycle / bundle_total * 100, 1
                ),
            },
        },
        "features": {
            "streaming": plan["allow_streaming"],
            "handoff": plan["allow_handoff"],
            "export": plan["allow_export"],
            "remove_branding": plan["allow_remove_branding"],
            "url_scraping": plan["allow_url_scraping"],
            "custom_css": bool(plan.get("allow_custom_css", False)),
            "agentic": plan.get("allow_agentic", False),
            "max_file_size_mb": plan["max_file_size_mb"],
            "max_scrape_pages": plan["max_scrape_pages"],
            "rate_limit_per_min": plan["rate_limit_per_min"],
            "themes": plan["themes_available"],
            "support": plan["support_level"],
            "api_keys": int(plan.get("max_api_keys", 0)),
        },
    }


@router.get("/subscription")
async def get_subscription(current_user: TokenData = Depends(get_current_user)) -> dict:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    # Self-heal: if this user's paid billing period has lapsed past the grace
    # window, materialize the downgrade to free NOW so the row is consistent for
    # this response and every other reader (quota checks, analytics, the widget).
    await expire_lapsed_subscription(pool, current_user.user_id)
    sub_row = await _get_or_create_subscription(pool, current_user.user_id)
    if not sub_row:
        return {
            "plan": "Free", "plan_id": "free", "status": "active",
            "is_subscription": False, "current_period_start": None,
            "current_period_end": None,
            "days_until_renewal": None, "topup_eligible": False,
            "plan_price_usd_cents": 0, "plan_price_inr_paise": 0,
        }

    plan_id = sub_row["plan_id"]
    status = sub_row["status"]
    plan_name = sub_row["plan_name"]
    period_start = sub_row["current_period_start"]
    period_end = sub_row["current_period_end"]
    remaining_queries = int(sub_row["remaining_queries"])

    # Defence-in-depth mirror of expire_lapsed_subscription: if the materializing
    # UPDATE above didn't land (e.g. a transient DB error on that call), still
    # report a lapsed paid subscription as expired/free — and zero the displayed
    # balance so we never render the "Free plan with 900 queries" inconsistency.
    grace_days = int(getattr(get_settings(), "subscription_lapse_grace_days", 3) or 0)
    if (
        plan_id not in ("free", TOPUP_PLAN_ID)
        and period_end is not None
        and period_end < datetime.now(timezone.utc) - timedelta(days=grace_days)
        and not sub_row["is_unlimited"]
        and not sub_row["custom_plan"]
        and not sub_row["payg_enabled"]
    ):
        plan_id, plan_name, status, remaining_queries = "free", "Free", "expired", 0

    # An active paid subscription is anything that isn't the free trial.
    is_subscription = plan_id != "free" and plan_id != TOPUP_PLAN_ID and status == "active"

    days_until_renewal: int | None = None
    if period_end is not None:
        delta = period_end - datetime.now(timezone.utc)
        days_until_renewal = max(0, delta.days)

    # Top-ups are paid-only and pointless right before a reset (they'd expire),
    # so we gate them on an active subscription with ≥N days left in the cycle.
    topup_eligible = bool(
        is_subscription
        and (days_until_renewal is None or days_until_renewal >= TOPUP_MIN_DAYS_BEFORE_RENEWAL)
    )

    # When the paid period lapsed to free above, there's no meaningful start.
    if plan_id == "free":
        period_start = None

    return {
        "plan": plan_name,
        "plan_id": plan_id,
        "status": status,
        "is_subscription": is_subscription,
        "stripe_customer_id": sub_row["stripe_customer_id"],
        "remaining_queries": remaining_queries,
        "total_queries_purchased": int(sub_row["total_queries_purchased"]),
        "current_period_start": period_start.isoformat() if period_start else None,
        "current_period_end": period_end.isoformat() if period_end else None,
        "days_until_renewal": days_until_renewal,
        "topup_eligible": topup_eligible,
        "topup_min_days": TOPUP_MIN_DAYS_BEFORE_RENEWAL,
        # List price of the current plan in both currencies (the actual amount
        # paid — incl. any discount — comes from the transaction history).
        "plan_price_usd_cents": int(sub_row["price_usd_cents"] or 0),
        "plan_price_inr_paise": int(sub_row["price_inr_paise"] or 0),
    }


@router.get("/transactions")
async def list_transactions(
    current_user: TokenData = Depends(get_current_user),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict:
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, plan_id, plan_name, amount_paid, currency, queries_added,
                      payment_gateway, payment_id, status, created_at
               FROM transactions
               WHERE user_id = $1
               ORDER BY created_at DESC
               LIMIT $2""",
            current_user.user_id, limit,
        )
    return {
        "transactions": [
            {
                "id": str(r["id"]),
                "plan_id": r["plan_id"],
                "plan_name": r["plan_name"],
                "amount_paid": int(r["amount_paid"]),
                "currency": r["currency"],
                "queries_added": int(r["queries_added"]),
                "payment_gateway": r["payment_gateway"],
                "payment_id": r["payment_id"],
                "status": r["status"],
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ]
    }


# ── /checkout/stripe ──────────────────────────────────────────────────────────

class StripeCheckoutIn(BaseModel):
    plan_id: str = Field(..., description="Plan ID to purchase", example="starter")
    success_url: str = Field(..., description="Redirect URL after successful payment")
    cancel_url: str = Field(..., description="Redirect URL if cancelled")
    # Either ``country`` (preferred) or ``region`` (legacy) selects pricing.
    country: str | None = Field(
        default=None,
        description="ISO-3166 alpha-2 country code. Overrides IP-based detection.",
        max_length=2,
    )
    region: str | None = Field(
        default=None,
        description="DEPRECATED — use ``country``. 'in' → IN, else US.",
    )


@router.post("/checkout/stripe")
async def checkout_stripe(
    body: StripeCheckoutIn,
    request: Request,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Create a one-time Stripe Checkout session (cards only).

    Returns ``{"url": "https://checkout.stripe.com/..."}``. The transaction
    row is inserted here in ``status='pending'`` so the webhook handler can
    look it up and credit queries idempotently on
    ``payment_intent.succeeded``.

    Currency is locked to whatever the IP-detected country (or the explicit
    ``country`` override) maps to in `server.currency`. Once Stripe has
    issued the session URL, the amount cannot be changed — the page that
    initiated checkout must have shown the same number.
    """
    if body.plan_id == "free":
        raise HTTPException(400, detail="Free plan does not require checkout")
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    plan = await _fetch_plan(pool, body.plan_id)
    if not plan:
        raise HTTPException(400, detail="Unknown plan")

    explicit_country = (body.country or country_from_legacy_region(body.region) or "").strip().upper() or None
    detected_country = explicit_country or await resolve_country(request)
    cur = currency_for_country(detected_country)
    currency = cur.code
    if cur.has_native_price and cur.code == "inr":
        amount_minor = _discounted(int(plan["price_inr_paise"] or 0), plan)
    else:
        amount_minor = _discounted(convert_usd_cents(int(plan["price_usd_cents"] or 0), cur), plan)
    if amount_minor <= 0:
        raise HTTPException(400, detail="Plan has no price configured for this region")

    stripe = _get_stripe()

    # Reuse the Stripe customer id from prior subscriptions so receipts /
    # tax data carry across purchases.
    sub_row = await _get_or_create_subscription(pool, current_user.user_id)
    customer_id = sub_row["stripe_customer_id"] if sub_row else None
    if not customer_id:
        customer = stripe.Customer.create(
            email=current_user.email,
            metadata={"user_id": str(current_user.user_id)},
        )
        customer_id = customer.id
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE subscriptions SET stripe_customer_id = $1 WHERE user_id = $2",
                customer_id, current_user.user_id,
            )

    session = stripe.checkout.Session.create(
        customer=customer_id,
        payment_method_types=["card"],
        mode="payment",
        line_items=[{
            "price_data": {
                "currency": currency,
                "product_data": {
                    "name": f"{plan['name']} pack",
                    "description": f"{plan['queries_included']} queries (one-time)",
                },
                "unit_amount": amount_minor,
            },
            "quantity": 1,
        }],
        payment_intent_data={
            "metadata": {
                "user_id": str(current_user.user_id),
                "plan_id": plan["id"],
                "queries_included": str(plan["queries_included"]),
            },
        },
        metadata={
            "user_id": str(current_user.user_id),
            "plan_id": plan["id"],
            "queries_included": str(plan["queries_included"]),
        },
        success_url=body.success_url,
        cancel_url=body.cancel_url,
    )

    # Record a pending transaction keyed on the Stripe session id. The
    # webhook will look this up by the resolved payment_intent id, so we
    # also store the session id as a placeholder — when the PI fires we'll
    # patch the row.
    try:
        await _record_transaction(
            pool,
            user_id=current_user.user_id,
            plan=plan,
            amount=amount_minor,
            currency=currency,
            gateway="stripe",
            payment_id=session.id,  # cs_test_xxx — replaced w/ pi_ id on settlement
            status="pending",
        )
    except Exception:
        # Stripe session already exists; if our row insert failed we can't
        # bail (user is mid-redirect). Webhook will still create one on the
        # payment_intent.succeeded path.
        pass

    return {"url": session.url, "session_id": session.id}


# ── /checkout/phonepe ─────────────────────────────────────────────────────────

class PhonePeCheckoutIn(BaseModel):
    plan_id: str = Field(..., description="Plan ID to purchase")
    success_url: str = Field(..., description="Browser redirect after payment completes")
    cancel_url: str = Field(..., description="Browser redirect if cancelled")
    mobile_number: str | None = Field(default=None, description="Optional, prefills UPI flow")


@router.post("/checkout/phonepe")
async def checkout_phonepe(
    body: PhonePeCheckoutIn,
    request: Request,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Initiate a PhonePe UPI payment (INR only).

    Returns ``{"url": "https://mercury-uat.phonepe.com/..."}`` — redirect the
    browser there. After payment, PhonePe redirects to ``success_url`` and
    fires an S2S callback to ``/api/webhooks/phonepe`` which credits queries.
    """
    if body.plan_id == "free":
        raise HTTPException(400, detail="Free plan does not require checkout")

    settings = get_settings()
    if not settings.phonepe_merchant_id or not settings.phonepe_salt_key:
        raise HTTPException(503, detail="PhonePe not configured")

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    plan = await _fetch_plan(pool, body.plan_id)
    if not plan:
        raise HTTPException(400, detail="Unknown plan")
    amount_paise = _discounted(int(plan["price_inr_paise"] or 0), plan)
    if amount_paise <= 0:
        raise HTTPException(400, detail="Plan has no INR price configured")

    # PhonePe transaction IDs must be unique per merchant; cap at 38 chars
    # (their limit). UUID hex (32 chars) + 'tx' prefix fits comfortably.
    txn_id = f"tx{uuid.uuid4().hex}"
    base = _base_url_from(request)
    callback_url = f"{base}/api/webhooks/phonepe"
    redirect_url = f"{body.success_url}?txn={txn_id}"

    await _record_transaction(
        pool,
        user_id=current_user.user_id,
        plan=plan,
        amount=amount_paise,
        currency="inr",
        gateway="phonepe",
        payment_id=txn_id,
        status="pending",
    )

    try:
        resp = await initiate_payment(
            merchant_transaction_id=txn_id,
            amount_paise=amount_paise,
            user_id=str(current_user.user_id),
            redirect_url=redirect_url,
            callback_url=callback_url,
            mobile_number=body.mobile_number,
        )
    except PhonePeError as e:
        await _settle_transaction(
            pool, gateway="phonepe", payment_id=txn_id, status="failed", error=str(e),
        )
        raise HTTPException(502, detail=f"PhonePe rejected payment: {e}")

    try:
        url = resp["data"]["instrumentResponse"]["redirectInfo"]["url"]
    except (KeyError, TypeError):
        raise HTTPException(502, detail="PhonePe response missing redirect URL")

    return {"url": url, "merchant_transaction_id": txn_id}


# ── /topup (paid subscribers only) ─────────────────────────────────────────────

async def _assert_topup_eligible(pool, user_id: UUID) -> dict:
    """Raise 403 unless the user is on an active paid subscription with enough
    days left in the cycle. Returns the subscription row on success."""
    sub_row = await _get_or_create_subscription(pool, user_id)
    plan_id = sub_row["plan_id"] if sub_row else "free"
    status = sub_row["status"] if sub_row else "active"
    if plan_id in ("free", TOPUP_PLAN_ID) or status != "active":
        raise HTTPException(
            403,
            detail={
                "detail": "Top-ups are available on an active paid subscription only.",
                "upgrade_url": "/app/pricing",
            },
        )
    period_end = sub_row["current_period_end"] if sub_row else None
    if period_end is not None:
        days_left = (period_end - datetime.now(timezone.utc)).days
        if days_left < TOPUP_MIN_DAYS_BEFORE_RENEWAL:
            raise HTTPException(
                409,
                detail={
                    "detail": (
                        f"Your plan renews in {max(0, days_left)} day(s). Top-up queries "
                        "would expire at renewal, so they're disabled this close to your "
                        "reset — your quota refreshes automatically."
                    ),
                    "days_until_renewal": max(0, days_left),
                },
            )
    return sub_row


# ── Razorpay: subscription checkout + top-up order + verify ────────────────────

async def _ensure_razorpay_plan(pool, plan: dict) -> str:
    """Return the Razorpay Plan id for a tier at its CURRENT effective price.

    Razorpay subscription Plans are immutable — the amount is baked in at
    creation. So we cache the plan id together with the amount it was minted for
    (``razorpay_plan_amount_paise``) and reuse it ONLY while that amount still
    matches what we'd charge today. The effective amount is derived live from
    ``price_inr_paise`` + the plan's discount (``_discounted`` → ``_disc_pct``,
    which auto-zeros an expired ``discount_until``). The moment the effective
    price changes — a discount is enabled, edited, or auto-expires — the cached
    amount stops matching and we mint a fresh plan at the new price.

    This is what keeps Razorpay in lock-step with the pricing shown everywhere
    else: without the amount check, a plan created while a 50%-off offer was live
    kept charging the discounted amount long after the offer ended.
    """
    amount_paise = _discounted(int(plan["price_inr_paise"] or 0), plan)
    if amount_paise <= 0:
        raise HTTPException(400, detail="Plan has no INR price configured")

    existing_id = plan.get("razorpay_plan_id")
    existing_amount = plan.get("razorpay_plan_amount_paise")
    if existing_id and existing_amount is not None and int(existing_amount) == amount_paise:
        return existing_id

    rzp_plan_id = await razorpay_client.create_plan(
        name=f"{plan['name']} (monthly)",
        amount_paise=amount_paise,
        notes={
            "plan_id": plan["id"],
            "queries_included": str(plan["queries_included"]),
            "amount_paise": str(amount_paise),
        },
    )
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE plans SET razorpay_plan_id = $1, razorpay_plan_amount_paise = $2 WHERE id = $3",
            rzp_plan_id, amount_paise, plan["id"],
        )
    return rzp_plan_id


class RazorpaySubscribeIn(BaseModel):
    plan_id: str = Field(..., description="Subscription tier to start", example="starter")


@router.post("/checkout/razorpay")
async def checkout_razorpay(
    body: RazorpaySubscribeIn,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Start a monthly Razorpay subscription for a paid tier.

    Creates a Razorpay Subscription and returns its id + the public key id.
    The frontend opens Razorpay checkout with that subscription_id; the user
    authorises the UPI Autopay / card mandate. Quota is granted by the
    ``subscription.charged`` webhook (and the /verify call) — never here.
    """
    if not razorpay_client.is_configured():
        raise HTTPException(503, detail="Razorpay not configured")
    if body.plan_id in ("free", TOPUP_PLAN_ID):
        raise HTTPException(400, detail="Not a subscription plan")
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    plan = await _fetch_plan(pool, body.plan_id)
    if not plan:
        raise HTTPException(400, detail="Unknown plan")
    if plan["is_one_time"] or plan["is_addon"]:
        raise HTTPException(400, detail="Not a subscription plan")

    rzp_plan_id = await _ensure_razorpay_plan(pool, plan)

    # Bind the subscription to a Razorpay Customer. Without this the mandate
    # token minted at checkout is orphaned (subscription.customer_id is None),
    # no renewal can be scheduled, and Razorpay cancels the subscription minutes
    # after the first charge — the "first cycle paid, then cancelled" bug.
    customer_id: str | None = None
    try:
        customer_id = await razorpay_client.create_or_fetch_customer(
            email=current_user.email
        )
    except RazorpayError as e:
        # Don't hard-fail checkout: a one-off charge still beats no sale, and
        # the webhook path grants the quota either way. Loudly logged so a
        # recurring-setup regression is visible instead of silent.
        logger.error(
            "razorpay: could not create/fetch customer for %s (%s); "
            "subscription will be created WITHOUT a customer and will not renew",
            current_user.user_id, e,
        )

    try:
        sub = await razorpay_client.create_subscription(
            rzp_plan_id,
            notes={
                "user_id": str(current_user.user_id),
                "plan_id": plan["id"],
                "queries_included": str(plan["queries_included"]),
                "purchase_type": "subscription",
            },
            customer_id=customer_id,
            email=current_user.email,
        )
    except RazorpayError as e:
        raise HTTPException(502, detail=f"Razorpay rejected the subscription: {e}")

    return {
        "subscription_id": sub["id"],
        "key_id": razorpay_client.public_key_id(),
        "plan_id": plan["id"],
        "plan_name": plan["name"],
        "amount": _discounted(int(plan["price_inr_paise"] or 0), plan),
        "currency": "INR",
        "queries_included": int(plan["queries_included"]),
        "prefill": {"email": current_user.email},
        "short_url": sub.get("short_url"),
    }


class TopupIn(BaseModel):
    # Reserved for future per-quantity top-ups; fixed at the single 100-query
    # SKU for now.
    pass


@router.post("/topup")
async def checkout_topup(current_user: TokenData = Depends(get_current_user)) -> dict:
    """Buy a one-time 100-query top-up (paid subscribers only) via Razorpay.

    Creates a Razorpay Order and returns its id + public key. Top-up queries
    are added to the balance after the monthly quota and expire at the next
    renewal (the reset SETs the balance). The ``payment.captured`` webhook
    (and /verify) credit the queries.
    """
    if not razorpay_client.is_configured():
        raise HTTPException(503, detail="Razorpay not configured")
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    await _assert_topup_eligible(pool, current_user.user_id)

    plan = await _fetch_plan(pool, TOPUP_PLAN_ID)
    if not plan:
        raise HTTPException(503, detail="Top-up product not configured")
    amount_paise = _discounted(int(plan["price_inr_paise"] or 0), plan)
    if amount_paise <= 0:
        raise HTTPException(400, detail="Top-up has no INR price configured")

    try:
        order = await razorpay_client.create_order(
            amount_paise=amount_paise,
            receipt=f"topup_{uuid.uuid4().hex[:24]}",
            notes={
                "user_id": str(current_user.user_id),
                "plan_id": TOPUP_PLAN_ID,
                "queries_included": str(plan["queries_included"]),
                "purchase_type": "topup",
            },
        )
    except RazorpayError as e:
        raise HTTPException(502, detail=f"Razorpay rejected the order: {e}")

    # Pending row keyed on the order id — both /verify and the webhook settle
    # it idempotently and read back user_id / queries_added.
    await _record_transaction(
        pool, user_id=current_user.user_id, plan=plan, amount=amount_paise,
        currency="inr", gateway="razorpay", payment_id=order["id"], status="pending",
    )

    return {
        "order_id": order["id"],
        "key_id": razorpay_client.public_key_id(),
        "amount": amount_paise,
        "currency": "INR",
        "queries_included": int(plan["queries_included"]),
        "prefill": {"email": current_user.email},
    }


class PaygTopupIn(BaseModel):
    # Money added to the prepaid PAYG wallet, in paise. Min ₹100, max ₹100,000.
    amount_paise: int = Field(..., ge=10000, le=10_000_000)


@router.post("/payg/topup")
async def payg_topup(
    body: PaygTopupIn,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Load the prepaid pay-as-you-go wallet via Razorpay. Real money in,
    credited to ``payg_balance_paise`` on success; each query then deducts the
    user's per-query rate. Only available once PAYG is enabled on the account
    (admin grants it from a custom-plan ticket)."""
    if not razorpay_client.is_configured():
        raise HTTPException(503, detail="Razorpay not configured")
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT payg_enabled, payg_rate_paise_per_query FROM subscriptions WHERE user_id = $1",
            current_user.user_id,
        )
    if not (row and row["payg_enabled"]):
        raise HTTPException(
            403,
            detail={
                "detail": "Pay-as-you-go isn't enabled on your account yet. Request it from Plans & Billing.",
                "upgrade_url": "/app/pricing",
            },
        )

    amount = int(body.amount_paise)
    plan = await _fetch_plan(pool, TOPUP_PLAN_ID)  # reused only as a valid plan_id FK for the txn row
    if not plan:
        raise HTTPException(503, detail="Billing product not configured")
    try:
        order = await razorpay_client.create_order(
            amount_paise=amount,
            receipt=f"payg_{uuid.uuid4().hex[:24]}",
            notes={
                "user_id": str(current_user.user_id),
                "plan_id": TOPUP_PLAN_ID,
                "purchase_type": "payg_topup",
            },
        )
    except RazorpayError as e:
        raise HTTPException(502, detail=f"Razorpay rejected the order: {e}")

    # Pending row keyed on order id; queries_added=0 (a PAYG top-up funds money,
    # not a fixed query count). _credit_payg_order reads amount_paid on settle.
    await _record_transaction(
        pool, user_id=current_user.user_id, plan=plan, amount=amount,
        currency="inr", gateway="razorpay", payment_id=order["id"],
        status="pending", queries_added=0,
    )
    rate = int(row["payg_rate_paise_per_query"] or 83)
    return {
        "order_id": order["id"],
        "key_id": razorpay_client.public_key_id(),
        "amount": amount,
        "currency": "INR",
        "approx_queries": amount // max(1, rate),
        "prefill": {"email": current_user.email},
    }


class RazorpayVerifyIn(BaseModel):
    kind: Literal["order", "subscription", "payg"] = Field(..., description="What was paid")
    razorpay_payment_id: str
    razorpay_signature: str
    razorpay_order_id: str | None = Field(default=None, description="Required when kind='order'")
    razorpay_subscription_id: str | None = Field(
        default=None, description="Required when kind='subscription'"
    )


@router.post("/razorpay/verify")
async def razorpay_verify(
    body: RazorpayVerifyIn,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Verify a Razorpay checkout callback signature and credit immediately.

    This is the synchronous, in-session credit path so the user sees their
    queries the moment checkout closes. The webhook is the authoritative
    backstop; both dedupe on the same payment/order id, so whichever lands
    first wins and the second is a no-op.
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    if body.kind in ("order", "payg"):
        if not razorpay_client.verify_order_signature(
            body.razorpay_order_id or "", body.razorpay_payment_id, body.razorpay_signature
        ):
            raise HTTPException(400, detail="Invalid payment signature")
        if body.kind == "payg":
            credited = await _credit_payg_order(pool, body.razorpay_order_id or "")
        else:
            credited = await _credit_topup_order(pool, body.razorpay_order_id or "", body.razorpay_payment_id)
        return {"ok": True, "credited": credited}

    # Subscription authorization payment.
    if not razorpay_client.verify_subscription_signature(
        body.razorpay_payment_id, body.razorpay_subscription_id or "", body.razorpay_signature
    ):
        raise HTTPException(400, detail="Invalid payment signature")
    try:
        sub = await razorpay_client.fetch_subscription(body.razorpay_subscription_id or "")
    except RazorpayError as e:
        raise HTTPException(502, detail=f"Could not load subscription: {e}")
    credited = await _grant_subscription_cycle(
        pool, sub, payment_id=body.razorpay_payment_id, amount=int(sub.get("plan_amount") or 0),
    )
    return {"ok": True, "credited": credited}


# ── Razorpay crediting helpers (shared by /verify and the webhook) ─────────────

async def _credit_topup_order(pool, order_id: str, payment_id: str) -> bool:
    """Settle a pending top-up order and credit its queries. Idempotent."""
    if not order_id:
        return False
    settled = await _settle_transaction(
        pool, gateway="razorpay", payment_id=order_id, status="success",
    )
    if settled is None:
        return False  # already processed, or no pending row
    await credit_topup(pool, UUID(str(settled["user_id"])), int(settled["queries_added"]))
    logger.info("Razorpay top-up: +%d queries to %s (order %s)",
                settled["queries_added"], settled["user_id"], order_id)
    return True


async def _credit_payg_order(pool, order_id: str) -> bool:
    """Settle a pending PAYG wallet top-up and credit its money. Idempotent."""
    if not order_id:
        return False
    settled = await _settle_transaction(
        pool, gateway="razorpay", payment_id=order_id, status="success",
    )
    if settled is None:
        return False
    await credit_payg_wallet(pool, UUID(str(settled["user_id"])), int(settled["amount_paid"]))
    logger.info("Razorpay PAYG: +%d paise to wallet of %s (order %s)",
                settled["amount_paid"], settled["user_id"], order_id)
    return True


async def _grant_subscription_cycle(pool, sub: dict, *, payment_id: str, amount: int = 0) -> bool:
    """Grant / reset the monthly quota for one subscription charge. Idempotent.

    ``sub`` is a Razorpay subscription entity (from fetch or webhook payload).
    Keyed on the charge's ``payment_id`` so the first charge and every renewal
    each credit exactly once, regardless of whether /verify or the webhook
    arrives first.
    """
    notes = sub.get("notes") or {}
    user_id_str = notes.get("user_id")
    plan_id = notes.get("plan_id")
    if not user_id_str or not plan_id:
        logger.warning("razorpay subscription %s missing notes (user_id/plan_id)", sub.get("id"))
        return False
    try:
        user_id = UUID(user_id_str)
    except ValueError:
        logger.warning("razorpay subscription %s has invalid user_id %r", sub.get("id"), user_id_str)
        return False

    plan = await _fetch_plan(pool, plan_id)
    if not plan:
        logger.warning("razorpay subscription references unknown plan_id=%s", plan_id)
        return False
    queries = int(plan["queries_included"])

    # Idempotency anchor: one transactions row per charge (payment_id).
    await _record_transaction(
        pool, user_id=user_id, plan=plan,
        amount=int(amount or plan["price_inr_paise"] or 0),
        currency="inr", gateway="razorpay", payment_id=payment_id, status="pending",
    )
    settled = await _settle_transaction(
        pool, gateway="razorpay", payment_id=payment_id, status="success",
    )
    if settled is None:
        logger.info("razorpay charge %s already processed — skipping reset (idempotent)", payment_id)
        return False

    period_start = _ts_to_dt(sub.get("current_start"))
    period_end = _ts_to_dt(sub.get("current_end"))
    if period_end is None:
        # Razorpay occasionally omits current_end on the first-charge payload.
        # Without a period anchor the lapse/expiry logic could never fire, so
        # fall back to ~one month from the cycle start (31 days, so we never
        # expire a live payer early). A later renewal charge overwrites this
        # with the gateway's real current_end.
        period_end = (period_start or datetime.now(timezone.utc)) + timedelta(days=31)
    await activate_subscription(
        pool, user_id, plan_id, queries,
        period_start=period_start,
        period_end=period_end,
        stripe_subscription_id=None,
    )
    # Persist the Razorpay subscription id so cancel/past-due lookups resolve.
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE subscriptions SET razorpay_subscription_id = $1 WHERE user_id = $2",
                sub.get("id"), user_id,
            )
    except Exception as e:  # noqa: BLE001
        logger.debug("could not store razorpay_subscription_id for %s: %s", user_id, e)
    logger.info("Razorpay subscription: reset %s to %d queries (plan=%s)", user_id, queries, plan_id)
    return True


# ── Razorpay webhook ───────────────────────────────────────────────────────────

@webhook_router.post("/razorpay")
async def razorpay_webhook(request: Request) -> dict:
    """Razorpay webhook — the authoritative credit path.

    Verifies ``X-Razorpay-Signature`` (HMAC of the raw body) then dispatches:
      * subscription.charged   → grant / reset the monthly quota
      * subscription.cancelled → revert the user to free
      * subscription.halted    → flag past_due (dunning)
      * payment.captured       → credit a top-up order
    """
    raw = await request.body()
    sig = request.headers.get("X-Razorpay-Signature", "")
    if not razorpay_client.verify_webhook_signature(raw, sig):
        logger.warning("Razorpay webhook signature check failed")
        raise HTTPException(400, detail="Invalid signature")

    try:
        event = json.loads(raw.decode("utf-8"))
    except Exception:
        raise HTTPException(400, detail="Invalid JSON")

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    etype = event.get("event", "")
    payload = event.get("payload") or {}
    sub_entity = (payload.get("subscription") or {}).get("entity") or {}
    pay_entity = (payload.get("payment") or {}).get("entity") or {}

    if etype == "subscription.charged":
        payment_id = pay_entity.get("id") or f"{sub_entity.get('id')}:{sub_entity.get('current_start')}"
        await _grant_subscription_cycle(
            pool, sub_entity, payment_id=payment_id, amount=int(pay_entity.get("amount") or 0),
        )
    elif etype == "subscription.cancelled":
        user_id = await _user_from_razorpay_subscription(pool, sub_entity)
        if user_id:
            await cancel_subscription(pool, user_id)
            logger.info(
                "razorpay subscription.cancelled: stopped renewals for %s "
                "(paid access retained until the query balance runs out)", user_id,
            )
    elif etype == "subscription.halted":
        user_id = await _user_from_razorpay_subscription(pool, sub_entity)
        if user_id:
            await mark_subscription_past_due(pool, user_id)
            logger.info("razorpay subscription.halted: marked %s past_due", user_id)
    elif etype == "payment.captured":
        # One-time orders (subscription charges come via subscription.charged):
        # query top-ups credit queries; PAYG top-ups credit the prepaid wallet.
        order_id = pay_entity.get("order_id")
        notes = pay_entity.get("notes") or {}
        ptype = notes.get("purchase_type")
        if order_id and ptype == "topup":
            await _credit_topup_order(pool, order_id, pay_entity.get("id", ""))
        elif order_id and ptype == "payg_topup":
            await _credit_payg_order(pool, order_id)

    return {"ok": True}


async def _user_from_razorpay_subscription(pool, sub_entity: dict) -> UUID | None:
    """Resolve our user_id from a Razorpay subscription entity (notes → DB)."""
    notes = sub_entity.get("notes") or {}
    uid = notes.get("user_id")
    if uid:
        try:
            return UUID(uid)
        except ValueError:
            pass
    sub_id = sub_entity.get("id")
    if sub_id:
        try:
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT user_id FROM subscriptions WHERE razorpay_subscription_id = $1", sub_id
                )
            if row and row["user_id"]:
                return row["user_id"]
        except Exception as e:  # noqa: BLE001
            logger.warning("_user_from_razorpay_subscription DB lookup failed: %s", e)
    return None


# ── Stripe webhook (DORMANT) ───────────────────────────────────────────────────

@webhook_router.post("/stripe")
async def stripe_webhook(request: Request) -> dict:
    """Handle Stripe webhook events. Credit queries on ``payment_intent.succeeded``."""
    settings = get_settings()
    if not settings.stripe_secret_key or not settings.stripe_webhook_secret:
        raise HTTPException(503, detail="Stripe not configured")
    payload = await request.body()
    sig = request.headers.get("stripe-signature", "")
    stripe = _get_stripe()
    try:
        event = stripe.Webhook.construct_event(payload, sig, settings.stripe_webhook_secret)
    except Exception as e:
        logger.warning("Stripe webhook signature failed: %s", e)
        raise HTTPException(400, detail="Invalid signature")

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    etype = event["type"]
    obj = event["data"]["object"]

    if etype == "payment_intent.succeeded":
        # One-time payments only (top-ups, and legacy packs). Subscription
        # quota is handled by invoice.paid, not here.
        await _handle_stripe_success(pool, obj)
    elif etype == "invoice.paid":
        # Fires on the first subscription invoice AND every renewal — the
        # single source of truth for granting/resetting the monthly quota.
        await _handle_invoice_paid(pool, obj)
    elif etype == "invoice.payment_failed":
        await _handle_invoice_failed(pool, obj)
    elif etype == "customer.subscription.deleted":
        await _handle_subscription_deleted(pool, obj)
    elif etype == "checkout.session.completed":
        # One-time ('payment' mode) sessions fire this AND
        # payment_intent.succeeded — we use this to patch our placeholder
        # row's payment_id to the real PI id. Subscription sessions have no
        # payment_intent and are handled via invoice.paid, so skip those.
        if obj.get("mode") == "payment":
            await _link_session_to_payment_intent(pool, obj)
    elif etype == "payment_intent.payment_failed":
        payment_id = obj.get("id")
        if payment_id:
            await _settle_transaction(
                pool, gateway="stripe", payment_id=payment_id,
                status="failed",
                error=obj.get("last_payment_error", {}).get("message", "Stripe payment failed"),
            )
    elif etype == "charge.refunded":
        pi = obj.get("payment_intent")
        if pi:
            await _settle_transaction(
                pool, gateway="stripe", payment_id=pi,
                status="refunded", error="Refunded via Stripe",
            )

    return {"ok": True}


def _ts_to_dt(ts) -> datetime | None:
    """Convert a Stripe unix timestamp to an aware datetime (None-safe)."""
    if not ts:
        return None
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc)
    except (TypeError, ValueError, OSError):
        return None


async def _handle_invoice_paid(pool, invoice: dict) -> None:
    """Grant / reset the monthly quota when a subscription invoice is paid.

    Idempotent: a transactions row keyed on the Stripe invoice id guards
    against duplicate webhook deliveries. The quota itself is a SET (reset),
    so even a rare double-fire would be harmless, but recording the invoice
    keeps the purchase history clean and one-row-per-cycle.
    """
    sub_id = invoice.get("subscription")
    invoice_id = invoice.get("id")
    if not sub_id or not invoice_id:
        return  # not a subscription invoice (e.g. a one-off) — ignore

    stripe = _get_stripe()
    try:
        sub = stripe.Subscription.retrieve(sub_id)
    except Exception as e:
        logger.exception("invoice.paid: failed to retrieve subscription %s: %s", sub_id, e)
        return

    metadata = (sub.get("metadata") or {})
    user_id_str = metadata.get("user_id")
    plan_id = metadata.get("plan_id")
    if not user_id_str or not plan_id:
        logger.warning("invoice.paid: subscription %s missing user_id/plan_id metadata", sub_id)
        return
    try:
        user_id = UUID(user_id_str)
    except ValueError:
        logger.warning("invoice.paid: subscription %s has invalid user_id %r", sub_id, user_id_str)
        return

    plan = await _fetch_plan(pool, plan_id)
    if not plan:
        logger.warning("invoice.paid: unknown plan_id=%s on subscription %s", plan_id, sub_id)
        return
    queries = int(plan["queries_included"])

    # Idempotency anchor: one transactions row per invoice.
    await _record_transaction(
        pool, user_id=user_id, plan=plan,
        amount=int(invoice.get("amount_paid", 0)),
        currency=(invoice.get("currency") or "usd").lower(),
        gateway="stripe", payment_id=invoice_id, status="pending",
    )
    settled = await _settle_transaction(
        pool, gateway="stripe", payment_id=invoice_id, status="success",
    )
    if settled is None:
        logger.info("invoice.paid: %s already processed — skipping reset (idempotent)", invoice_id)
        return

    await activate_subscription(
        pool, user_id, plan_id, queries,
        period_start=_ts_to_dt(sub.get("current_period_start")),
        period_end=_ts_to_dt(sub.get("current_period_end")),
        stripe_subscription_id=sub_id,
    )
    logger.info(
        "invoice.paid: reset %s to %d queries (plan=%s, reason=%s)",
        user_id, queries, plan_id, invoice.get("billing_reason"),
    )


async def _user_from_stripe_subscription(pool, sub_id: str) -> UUID | None:
    """Resolve our user_id from a Stripe subscription id.

    Prefers the local subscriptions row (no API call); falls back to reading
    the subscription's metadata from Stripe when we haven't stored the id yet.
    """
    if not sub_id:
        return None
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT user_id FROM subscriptions WHERE stripe_subscription_id = $1", sub_id
            )
        if row and row["user_id"]:
            return row["user_id"]
    except Exception as e:
        logger.warning("_user_from_stripe_subscription: DB lookup failed for %s: %s", sub_id, e)
    # Fallback: ask Stripe for the metadata we stamped at creation.
    try:
        sub = _get_stripe().Subscription.retrieve(sub_id)
        uid = (sub.get("metadata") or {}).get("user_id")
        return UUID(uid) if uid else None
    except Exception:
        return None


async def _handle_invoice_failed(pool, invoice: dict) -> None:
    """Flag the subscription past_due after a failed renewal charge."""
    sub_id = invoice.get("subscription")
    if not sub_id:
        return
    user_id = await _user_from_stripe_subscription(pool, sub_id)
    if user_id:
        await mark_subscription_past_due(pool, user_id)
        logger.info("invoice.payment_failed: marked %s past_due (sub=%s)", user_id, sub_id)


async def _handle_subscription_deleted(pool, sub: dict) -> None:
    """Revert the user to free when Stripe deletes the subscription."""
    sub_id = sub.get("id")
    user_id = await _user_from_stripe_subscription(pool, sub_id)
    if not user_id:
        uid = (sub.get("metadata") or {}).get("user_id")
        try:
            user_id = UUID(uid) if uid else None
        except ValueError:
            user_id = None
    if user_id:
        await cancel_subscription(pool, user_id)
        logger.info(
            "customer.subscription.deleted: stopped renewals for %s "
            "(paid access retained until balance runs out, sub=%s)", user_id, sub_id,
        )


async def _link_session_to_payment_intent(pool, session: dict) -> None:
    """Patch our placeholder Stripe row so payment_id matches the PI id."""
    session_id = session.get("id")
    payment_intent = session.get("payment_intent")
    if not session_id or not payment_intent:
        return
    async with pool.acquire() as conn:
        await conn.execute(
            """UPDATE transactions SET payment_id = $1, updated_at = now()
               WHERE payment_gateway = 'stripe' AND payment_id = $2
                 AND status = 'pending'""",
            payment_intent, session_id,
        )


async def _handle_stripe_success(pool, payment_intent: dict) -> None:
    pi_id = payment_intent.get("id")
    if not pi_id:
        return
    metadata = payment_intent.get("metadata") or {}
    user_id_str = metadata.get("user_id")
    plan_id = metadata.get("plan_id")
    queries_str = metadata.get("queries_included") or "0"

    if not user_id_str or not plan_id:
        logger.warning("Stripe PI %s missing metadata (user_id/plan_id) — cannot credit", pi_id)
        return

    try:
        user_id = UUID(user_id_str)
    except ValueError:
        logger.warning("Stripe PI %s has invalid user_id %r", pi_id, user_id_str)
        return
    try:
        queries = int(queries_str)
    except (TypeError, ValueError):
        queries = 0

    # If we don't have a placeholder row yet (e.g. session-completed fired
    # after PI-succeeded — rare but possible), insert one now so the
    # idempotency check has something to land on.
    plan = await _fetch_plan(pool, plan_id)
    if not plan:
        logger.warning("Stripe PI %s references unknown plan_id=%s", pi_id, plan_id)
        return

    await _record_transaction(
        pool,
        user_id=user_id,
        plan=plan,
        amount=int(payment_intent.get("amount", 0)),
        currency=(payment_intent.get("currency") or "usd").lower(),
        gateway="stripe",
        payment_id=pi_id,
        status="pending",
    )

    settled = await _settle_transaction(
        pool, gateway="stripe", payment_id=pi_id, status="success"
    )
    if settled is None:
        # Already settled — webhook replay. Nothing to do.
        logger.info("Stripe PI %s already settled — skipping credit (idempotent)", pi_id)
        return

    granted = queries or int(plan["queries_included"])
    if metadata.get("purchase_type") == "topup" or plan_id == TOPUP_PLAN_ID:
        # Top-up: add to balance without changing the user's subscription tier.
        await credit_topup(pool, user_id, granted)
        logger.info("Top-up: added %d queries to %s via Stripe PI %s", granted, user_id, pi_id)
    else:
        await credit_queries(pool, user_id, granted, plan_id)
        logger.info("Credited %d queries to %s via Stripe PI %s", granted, user_id, pi_id)


# ── PhonePe webhook ──────────────────────────────────────────────────────────

@webhook_router.post("/phonepe")
async def phonepe_webhook(request: Request) -> dict:
    """PhonePe S2S callback.

    The body is ``{"response": "<base64>"}`` and the X-VERIFY header is
    ``sha256(base64Body + saltKey)###saltIndex``. We:

      1. Verify the X-VERIFY signature (fail closed).
      2. Decode the envelope and look up the transaction row.
      3. Independently call the PhonePe status API as a second-line check.
      4. Settle the transaction (idempotent via UNIQUE constraint).
      5. Credit queries if SUCCESS.
    """
    body_bytes = await request.body()
    try:
        envelope = json.loads(body_bytes.decode("utf-8"))
    except Exception:
        raise HTTPException(400, detail="Invalid JSON")

    body_b64 = envelope.get("response") or envelope.get("request") or ""
    x_verify = request.headers.get("X-VERIFY", "")
    if not body_b64 or not verify_callback_signature(body_b64, x_verify):
        logger.warning("PhonePe callback signature check failed")
        raise HTTPException(400, detail="Invalid signature")

    try:
        decoded = decode_callback_payload(body_b64)
    except PhonePeError as e:
        raise HTTPException(400, detail=str(e))

    data = decoded.get("data") or {}
    txn_id = data.get("merchantTransactionId") or decoded.get("merchantTransactionId")
    if not txn_id:
        raise HTTPException(400, detail="Callback missing merchantTransactionId")

    code = decoded.get("code") or data.get("code") or ""
    # PhonePe sends SUCCESS / PAYMENT_SUCCESS / PAYMENT_DECLINED / etc. The
    # S2S response is replayable, so we *also* call the status API directly
    # before crediting — defence in depth.
    try:
        status = await fetch_status(txn_id)
        status_code = status.get("code", "")
        status_data = status.get("data") or {}
        responseCode = status_data.get("responseCode") or status_data.get("state") or status_code
        is_success = status.get("success") and status_code in ("PAYMENT_SUCCESS", "SUCCESS")
    except PhonePeError as e:
        logger.exception("PhonePe status check failed for %s: %s", txn_id, e)
        is_success = False
        responseCode = "STATUS_CHECK_FAILED"

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    if is_success:
        settled = await _settle_transaction(
            pool, gateway="phonepe", payment_id=txn_id, status="success",
        )
        if settled:
            settled_user = UUID(str(settled["user_id"]))
            added = int(settled["queries_added"])
            if settled["plan_id"] == TOPUP_PLAN_ID:
                # Top-up: add to balance without touching the subscription tier.
                await credit_topup(pool, settled_user, added)
            else:
                await credit_queries(pool, settled_user, added, settled["plan_id"])
            logger.info(
                "Credited %d queries to %s via PhonePe %s",
                added, settled["user_id"], txn_id,
            )
    else:
        await _settle_transaction(
            pool, gateway="phonepe", payment_id=txn_id, status="failed",
            error=f"PhonePe declined: code={code} responseCode={responseCode}",
        )

    return {"ok": True}
