"""
Phase Query-Packs: query-pack billing endpoints.

Pricing model: one-time query-pack purchases (NOT subscriptions).
Queries are a lifetime balance — they don't expire and don't reset monthly.

Six tiers seeded by migration 016 / schema.sql:
    Free      $0    15 queries     (auto-granted on signup)
    Starter   $5    700 queries
    Basic     $10   1,400 queries
    Standard  $15   2,100 queries
    Pro       $25   3,500 queries
    Business  $50   7,000 queries

Payment gateways:
    Stripe  — cards worldwide (one-time PaymentIntent, mode='payment')
    PhonePe — UPI (PhonePe + GPay) — INR only, India only

Endpoints:
    GET  /api/billing/plans            — public; list active plans + region pricing
    GET  /api/billing/balance          — current user's remaining queries
    GET  /api/billing/usage            — full plan + balance + feature flags
    GET  /api/billing/subscription     — current plan / status
    GET  /api/billing/transactions     — current user's purchase history
    POST /api/billing/checkout/stripe  — Stripe one-time checkout (cards)
    POST /api/billing/checkout/phonepe — PhonePe UPI initiate (INR only)
    POST /api/webhooks/stripe          — Stripe webhook (signature verified)
    POST /api/webhooks/phonepe         — PhonePe S2S callback (X-VERIFY checked)
"""
from __future__ import annotations

import json
import logging
import uuid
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
from server.usage import (
    credit_queries,
    get_plan_for_user,
    get_query_balance,
)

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
            """SELECT s.*, p.name AS plan_name, p.queries_included
               FROM subscriptions s JOIN plans p ON p.id = s.plan_id
               WHERE s.user_id = $1""",
            user_id,
        )
        if not row:
            await conn.execute(
                """INSERT INTO subscriptions (user_id, plan_id, status, remaining_queries)
                   VALUES ($1, 'free', 'active', 15)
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
                      stripe_price_id_usd, stripe_price_id_inr, is_one_time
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
) -> str | None:
    """Insert a transactions row idempotently.

    Returns the transaction id when newly inserted, ``None`` when the
    (gateway, payment_id) pair already exists — that's our idempotency
    guarantee. Callers MUST treat ``None`` as "webhook already processed,
    do nothing."
    """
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
                int(plan["queries_included"]), gateway, payment_id, status,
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
                """SELECT id, user_id, plan_id, queries_added, status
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

def _plan_pricing(plan_row: dict, currency: CurrencyInfo) -> tuple[int, str, float]:
    """Return (amount_in_minor_units, display_string, amount_in_major_units) for a plan in *currency*.

    INR uses the explicit ``price_inr_paise`` column so we charge a clean rupee
    figure (no fractional paise after FX rounding). Every other currency is
    converted from the canonical USD price.
    """
    if currency.has_native_price and currency.code == "inr":
        amount_minor = int(plan_row["price_inr_paise"] or 0)
    else:
        amount_minor = convert_usd_cents(int(plan_row["price_usd_cents"] or 0), currency)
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
    currency = currency_for_country(country)
    settings = get_settings()
    # PhonePe is enabled only when the merchant credentials are configured.
    # When India is detected but PhonePe is not provisioned, callers fall
    # back to Stripe-INR (which is what `currency.gateway` reports next).
    gateway = currency.gateway
    if gateway == "phonepe" and not settings.phonepe_merchant_id:
        gateway = "stripe"
    return {
        "country": country,            # may be None when geo couldn't resolve
        "currency": currency.code,
        "currency_symbol": currency.symbol,
        "gateway": gateway,            # "stripe" | "phonepe"
        "supports_upi": gateway == "phonepe",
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
    """Return all active query packs priced in the caller's local currency.

    Currency resolution order:
      1. ``country`` query param (explicit override)
      2. Legacy ``region`` query param (back-compat for old widget bundles)
      3. IP-based geolocation
      4. USD fallback
    """
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    explicit_country = (country or country_from_legacy_region(region) or "").strip().upper() or None
    detected_country = explicit_country or await resolve_country(request)
    currency = currency_for_country(detected_country)
    settings = get_settings()
    gateway = currency.gateway
    if gateway == "phonepe" and not settings.phonepe_merchant_id:
        gateway = "stripe"

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, name, query_limit, queries_included, document_limit,
                      project_limit, max_file_size_mb, max_api_keys, max_scrape_pages,
                      rate_limit_per_min, allow_streaming, allow_handoff, allow_export,
                      allow_remove_branding, allow_custom_css, allow_url_scraping,
                      allow_agentic, analytics_level, themes_available, support_level,
                      price_usd_cents, price_inr_paise, is_one_time, sort_order
               FROM plans WHERE active = TRUE ORDER BY sort_order"""
        )

    plans_out = []
    for r in rows:
        _amount_minor, price_display, price_val = _plan_pricing(dict(r), currency)
        plans_out.append({
            "id": r["id"],
            "name": r["name"],
            "price": price_val,
            "price_display": price_display,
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
        "plans": plans_out,
        "supports_upi": gateway == "phonepe",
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

    sub_row = await _get_or_create_subscription(pool, current_user.user_id)
    plan = await get_plan_for_user(pool, current_user.user_id)
    balance = await get_query_balance(pool, current_user.user_id)

    remaining = balance["remaining"]
    purchased = balance["purchased"]
    used = balance["used"]
    bundle_total = int(plan.get("queries_included") or 15)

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
                "used": used,
                "limit": purchased + 15 if purchased else 15,
                "remaining": remaining,
                "percent": 0.0 if (purchased + 15) == 0 else round(
                    used / max(purchased + 15, 1) * 100, 1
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
    sub_row = await _get_or_create_subscription(pool, current_user.user_id)
    if not sub_row:
        return {"plan": "Free", "plan_id": "free", "status": "active"}
    return {
        "plan": sub_row["plan_name"],
        "plan_id": sub_row["plan_id"],
        "status": sub_row["status"],
        "stripe_customer_id": sub_row["stripe_customer_id"],
        "remaining_queries": int(sub_row["remaining_queries"]),
        "total_queries_purchased": int(sub_row["total_queries_purchased"]),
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
        amount_minor = int(plan["price_inr_paise"] or 0)
    else:
        amount_minor = convert_usd_cents(int(plan["price_usd_cents"] or 0), cur)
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
    amount_paise = int(plan["price_inr_paise"])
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


# ── Stripe webhook ────────────────────────────────────────────────────────────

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
        await _handle_stripe_success(pool, obj)
    elif etype == "checkout.session.completed":
        # mode='payment' sessions fire this AND payment_intent.succeeded — we
        # use this one to patch our placeholder row's payment_id to the real
        # PI id so future status calls work.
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

    await credit_queries(pool, user_id, queries or int(plan["queries_included"]), plan_id)
    logger.info("Credited %d queries to %s via Stripe PI %s", queries, user_id, pi_id)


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
            await credit_queries(
                pool,
                UUID(str(settled["user_id"])),
                int(settled["queries_added"]),
                settled["plan_id"],
            )
            logger.info(
                "Credited %d queries to %s via PhonePe %s",
                settled["queries_added"], settled["user_id"], txn_id,
            )
    else:
        await _settle_transaction(
            pool, gateway="phonepe", payment_id=txn_id, status="failed",
            error=f"PhonePe declined: code={code} responseCode={responseCode}",
        )

    return {"ok": True}
