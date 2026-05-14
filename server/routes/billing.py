"""
Phase Billing: Stripe billing endpoints — 7-tier plans with geographical pricing and UPI support.

STRIPE SETUP:
1. Create a Stripe account (stripe.com). For India UPI: use Stripe India.
2. Create ONE product: "BotGPT Subscription"
3. Create 12 prices under it (6 paid plans × 2 currencies):
   - Starter:    $12/mo (USD) + ₹499/mo (INR)
   - Growth:     $29/mo (USD) + ₹1,499/mo (INR)
   - Pro:        $59/mo (USD) + ₹2,999/mo (INR)
   - Business:  $119/mo (USD) + ₹5,999/mo (INR)
   - Scale:     $249/mo (USD) + ₹12,999/mo (INR)
   - Enterprise: $499/mo (USD) + ₹24,999/mo (INR)
4. Copy each price_xxx ID and update the plans table:
   UPDATE plans SET stripe_price_id_usd='price_xxx', stripe_price_id_inr='price_yyy' WHERE id='starter';
5. Enable UPI: Dashboard → Settings → Payment Methods → UPI
6. Create webhook endpoint: https://yourdomain.com/api/billing/webhook
   Events: checkout.session.completed, customer.subscription.created,
   customer.subscription.updated, customer.subscription.deleted,
   invoice.payment_failed, invoice.payment_succeeded
7. Copy webhook secret to STRIPE_WEBHOOK_SECRET env var
8. No free trials — all plans charge immediately on subscribe.

GET  /api/billing/plans        — public; list all plans with geographical pricing
POST /api/billing/checkout     — create Stripe Checkout session (supports UPI for INR)
POST /api/billing/webhook      — handle Stripe webhook events (no auth, signature verified)
POST /api/billing/portal       — Stripe customer portal redirect URL
POST /api/billing/change-plan  — upgrade/downgrade subscription
POST /api/billing/cancel       — cancel subscription at period end
GET  /api/billing/usage        — current usage + plan features
GET  /api/billing/subscription — current subscription status
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

import os

from server.auth import TokenData, get_current_user
from server.config import get_settings
from server.database import get_pool
from server.usage import get_plan_for_user, invalidate_plan_cache

_MOCK_BILLING = os.getenv("MOCK_BILLING", "false").lower() in ("1", "true", "yes")

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/billing", tags=["billing"])


def _get_stripe():
    import stripe
    settings = get_settings()
    stripe.api_key = settings.stripe_secret_key
    return stripe


def _current_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


async def _get_or_create_subscription(pool, user_id: UUID):
    """Return subscription row for user; auto-create free plan entry if none exists."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT s.*, p.name AS plan_name, p.query_limit, p.document_limit,
                      p.project_limit, p.max_api_keys
               FROM subscriptions s JOIN plans p ON p.id = s.plan_id
               WHERE s.user_id = $1""",
            user_id,
        )
        if not row:
            row = await conn.fetchrow(
                "INSERT INTO subscriptions (user_id, plan_id, status) VALUES ($1, 'free', 'active') "
                "ON CONFLICT DO NOTHING RETURNING *",
                user_id,
            )
            if row:
                row = await conn.fetchrow(
                    """SELECT s.*, p.name AS plan_name, p.query_limit, p.document_limit,
                              p.project_limit, p.max_api_keys
                       FROM subscriptions s JOIN plans p ON p.id = s.plan_id
                       WHERE s.user_id = $1""",
                    user_id,
                )
    return row


# ── Plans endpoint (public) ────────────────────────────────────────────────────

@router.get("/plans")
async def list_plans(
    region: str = Query(default="global", description="'in' for India (INR), anything else for global (USD)"),
) -> dict:
    """Return all active plans with geographical pricing. Public endpoint — no auth required."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    use_inr = region.lower() == "in"
    currency = "inr" if use_inr else "usd"
    currency_symbol = "₹" if use_inr else "$"

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, name, query_limit, document_limit, project_limit,
                      max_file_size_mb, max_api_keys, max_scrape_pages, rate_limit_per_min,
                      allow_streaming, allow_handoff, allow_export, allow_remove_branding,
                      allow_custom_css, allow_url_scraping, allow_agentic, analytics_level,
                      themes_available, support_level, price_usd_cents, price_inr_paise,
                      sort_order
               FROM plans WHERE active = TRUE ORDER BY sort_order""",
        )

    plans_out = []
    for r in rows:
        if use_inr:
            price_minor = r["price_inr_paise"]
            price_val = price_minor / 100
            price_display = f"₹{int(price_val):,}" if price_val == int(price_val) else f"₹{price_val:,.2f}"
        else:
            price_minor = r["price_usd_cents"]
            price_val = price_minor / 100
            price_display = f"${int(price_val)}" if price_val == int(price_val) else f"${price_val:.2f}"

        period = "forever" if r["id"] == "free" else "month"

        plans_out.append({
            "id": r["id"],
            "name": r["name"],
            "price": price_val,
            "price_display": price_display,
            "period": period,
            "query_limit": r["query_limit"],
            "document_limit": r["document_limit"],
            "project_limit": r["project_limit"],
            "max_file_size_mb": r["max_file_size_mb"],
            "features": {
                "streaming": r["allow_streaming"],
                "handoff": r["allow_handoff"],
                "export": r["allow_export"],
                "remove_branding": r["allow_remove_branding"],
                "url_scraping": r["allow_url_scraping"],
                "api_keys": r["max_api_keys"],
                "themes": r["themes_available"],
                "support": r["support_level"],
                "rate_limit_per_min": r["rate_limit_per_min"],
                "max_scrape_pages": r["max_scrape_pages"],
                "agentic": r["allow_agentic"],
            },
        })

    return {
        "region": region.lower(),
        "currency": currency,
        "currency_symbol": currency_symbol,
        "plans": plans_out,
    }


# ── Checkout ───────────────────────────────────────────────────────────────────

class CheckoutIn(BaseModel):
    plan_id: str = Field(..., description="Plan ID to subscribe to", example="growth")
    success_url: str = Field(..., description="Redirect URL after successful checkout")
    cancel_url: str = Field(..., description="Redirect URL if checkout is cancelled")
    region: str = Field(default="global", description="'in' for India (INR/UPI), anything else for USD")


@router.post("/checkout")
async def create_checkout(
    body: CheckoutIn,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Create a Stripe Checkout session. Returns {url}. No free trials — payment is immediate."""
    settings = get_settings()
    if not settings.stripe_secret_key:
        raise HTTPException(503, detail="Billing not configured")
    if body.plan_id == "free":
        raise HTTPException(400, detail="Cannot checkout for the Free plan")
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    use_inr = body.region.lower() == "in"
    price_col = "stripe_price_id_inr" if use_inr else "stripe_price_id_usd"

    async with pool.acquire() as conn:
        plan = await conn.fetchrow(
            f"SELECT {price_col}, name FROM plans WHERE id = $1 AND active = TRUE",
            body.plan_id,
        )
    if not plan or not plan[price_col]:
        raise HTTPException(400, detail="Invalid plan or Stripe price not configured for this region")

    stripe = _get_stripe()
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

    payment_methods = ["card", "upi"] if use_inr else ["card"]
    region = "in" if use_inr else "global"

    session = stripe.checkout.Session.create(
        customer=customer_id,
        payment_method_types=payment_methods,
        line_items=[{"price": plan[price_col], "quantity": 1}],
        mode="subscription",
        success_url=body.success_url,
        cancel_url=body.cancel_url,
        metadata={
            "user_id": str(current_user.user_id),
            "plan_id": body.plan_id,
            "region": region,
        },
    )
    return {"url": session.url}


# ── Webhook ────────────────────────────────────────────────────────────────────

@router.post("/webhook")
async def stripe_webhook(request: Request) -> dict:
    """Handle Stripe webhook events. No auth — signature verified."""
    settings = get_settings()
    if not settings.stripe_secret_key:
        raise HTTPException(503, detail="Billing not configured")
    payload = await request.body()
    sig = request.headers.get("stripe-signature", "")
    stripe = _get_stripe()
    try:
        event = stripe.Webhook.construct_event(payload, sig, settings.stripe_webhook_secret)
    except Exception as e:
        logger.warning("Webhook signature verification failed: %s", e)
        raise HTTPException(400, detail="Invalid signature")

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    etype = event["type"]

    if etype == "checkout.session.completed":
        session = event["data"]["object"]
        user_id_str = session.get("metadata", {}).get("user_id")
        plan_id = session.get("metadata", {}).get("plan_id", "free")
        region = session.get("metadata", {}).get("region", "global")
        currency = "inr" if region == "in" else "usd"
        stripe_sub_id = session.get("subscription")
        customer_id = session.get("customer")
        if user_id_str and stripe_sub_id:
            uid = UUID(user_id_str)
            async with pool.acquire() as conn:
                await conn.execute(
                    """UPDATE subscriptions
                       SET stripe_subscription_id=$1, stripe_customer_id=$2,
                           plan_id=$3, status='active', currency=$4, region=$5, updated_at=now()
                       WHERE user_id=$6""",
                    stripe_sub_id, customer_id, plan_id, currency, region, uid,
                )
            invalidate_plan_cache(uid)

    elif etype in ("customer.subscription.created", "customer.subscription.updated"):
        sub = event["data"]["object"]
        user_id_str = sub.get("metadata", {}).get("user_id")
        if not user_id_str:
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT user_id FROM subscriptions WHERE stripe_customer_id = $1",
                    sub["customer"],
                )
            if row:
                user_id_str = str(row["user_id"])
        if user_id_str:
            plan_id = sub.get("metadata", {}).get("plan_id", "free")
            start = datetime.fromtimestamp(sub["current_period_start"], tz=timezone.utc)
            end = datetime.fromtimestamp(sub["current_period_end"], tz=timezone.utc)
            uid = UUID(user_id_str)
            async with pool.acquire() as conn:
                await conn.execute(
                    """UPDATE subscriptions SET stripe_subscription_id=$1, stripe_customer_id=$2,
                       plan_id=$3, status=$4, current_period_start=$5, current_period_end=$6,
                       updated_at=now() WHERE user_id=$7""",
                    sub["id"], sub["customer"], plan_id, sub["status"], start, end, uid,
                )
            invalidate_plan_cache(uid)

    elif etype == "customer.subscription.deleted":
        sub = event["data"]["object"]
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT user_id FROM subscriptions WHERE stripe_subscription_id = $1",
                sub["id"],
            )
            await conn.execute(
                """UPDATE subscriptions SET plan_id='free', status='canceled',
                   stripe_subscription_id=NULL, currency='usd', region='global', updated_at=now()
                   WHERE stripe_subscription_id=$1""",
                sub["id"],
            )
        if row:
            invalidate_plan_cache(row["user_id"])

    elif etype == "invoice.payment_failed":
        invoice = event["data"]["object"]
        customer_id = invoice.get("customer")
        subscription_id = invoice.get("subscription")
        attempt_count = invoice.get("attempt_count", 1)
        logger.warning(
            "invoice.payment_failed: customer=%s subscription=%s attempt=%s",
            customer_id, subscription_id, attempt_count,
        )
        if subscription_id:
            async with pool.acquire() as conn:
                if attempt_count >= 3:
                    row = await conn.fetchrow(
                        "SELECT user_id FROM subscriptions WHERE stripe_subscription_id = $1",
                        subscription_id,
                    )
                    await conn.execute(
                        """UPDATE subscriptions SET status='unpaid', plan_id='free',
                           stripe_subscription_id=NULL, updated_at=now()
                           WHERE stripe_subscription_id=$1""",
                        subscription_id,
                    )
                    if row:
                        invalidate_plan_cache(row["user_id"])
                else:
                    row = await conn.fetchrow(
                        "SELECT user_id FROM subscriptions WHERE stripe_subscription_id = $1",
                        subscription_id,
                    )
                    await conn.execute(
                        "UPDATE subscriptions SET status='past_due', updated_at=now() "
                        "WHERE stripe_subscription_id=$1",
                        subscription_id,
                    )
                    if row:
                        invalidate_plan_cache(row["user_id"])

    elif etype == "invoice.payment_succeeded":
        invoice = event["data"]["object"]
        subscription_id = invoice.get("subscription")
        if subscription_id:
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT user_id FROM subscriptions WHERE stripe_subscription_id = $1",
                    subscription_id,
                )
                await conn.execute(
                    "UPDATE subscriptions SET status='active', updated_at=now() "
                    "WHERE stripe_subscription_id=$1",
                    subscription_id,
                )
            if row:
                invalidate_plan_cache(row["user_id"])

    return {"ok": True}


# ── Customer portal ────────────────────────────────────────────────────────────

@router.post("/portal")
async def billing_portal(
    return_url: str = Query(...),
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Create a Stripe customer portal session and return the URL."""
    settings = get_settings()
    if not settings.stripe_secret_key:
        raise HTTPException(503, detail="Billing not configured")
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    sub_row = await _get_or_create_subscription(pool, current_user.user_id)
    customer_id = sub_row["stripe_customer_id"] if sub_row else None
    if not customer_id:
        raise HTTPException(400, detail="No billing account found. Please subscribe first.")
    stripe = _get_stripe()
    session = stripe.billing_portal.Session.create(customer=customer_id, return_url=return_url)
    return {"url": session.url}


# ── Change plan ────────────────────────────────────────────────────────────────

class ChangePlanIn(BaseModel):
    plan_id: str = Field(..., description="Target plan ID", example="pro")
    region: str = Field(default="global", description="'in' for India (INR), anything else for USD")


@router.post("/change-plan")
async def change_plan(
    body: ChangePlanIn,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Upgrade, downgrade, or cancel to free plan. For users without a Stripe subscription, returns checkout_required."""
    settings = get_settings()
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    sub_row = await _get_or_create_subscription(pool, current_user.user_id)
    stripe_sub_id = sub_row["stripe_subscription_id"] if sub_row else None

    # Downgrade to free
    if body.plan_id == "free":
        if stripe_sub_id and settings.stripe_secret_key:
            stripe = _get_stripe()
            stripe_sub = stripe.Subscription.modify(stripe_sub_id, cancel_at_period_end=True)
            period_end = datetime.fromtimestamp(stripe_sub["current_period_end"], tz=timezone.utc)
            period_end_str = period_end.strftime("%B %d, %Y")
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE subscriptions SET plan_id='free', status='canceling', updated_at=now() WHERE user_id=$1",
                    current_user.user_id,
                )
            invalidate_plan_cache(current_user.user_id)
            return {
                "action": "downgraded",
                "message": f"Downgraded to Free. Paid features available until {period_end_str}.",
            }
        else:
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE subscriptions SET plan_id='free', updated_at=now() WHERE user_id=$1",
                    current_user.user_id,
                )
            invalidate_plan_cache(current_user.user_id)
            return {"action": "downgraded", "message": "Downgraded to Free plan."}

    # User has no paid subscription — need to go through checkout
    if not stripe_sub_id:
        return {
            "action": "checkout_required",
            "message": "Redirecting to checkout...",
        }

    # Modify existing subscription (prorate)
    if not settings.stripe_secret_key:
        raise HTTPException(503, detail="Billing not configured")

    use_inr = body.region.lower() == "in"
    price_col = "stripe_price_id_inr" if use_inr else "stripe_price_id_usd"
    async with pool.acquire() as conn:
        plan_row = await conn.fetchrow(
            f"SELECT {price_col}, name FROM plans WHERE id = $1 AND active = TRUE",
            body.plan_id,
        )
    if not plan_row or not plan_row[price_col]:
        raise HTTPException(400, detail="Invalid plan or Stripe price not configured for this region")

    stripe = _get_stripe()
    stripe_sub = stripe.Subscription.retrieve(stripe_sub_id)
    item_id = stripe_sub["items"]["data"][0]["id"]
    stripe.Subscription.modify(
        stripe_sub_id,
        items=[{"id": item_id, "price": plan_row[price_col]}],
        proration_behavior="create_prorations",
    )
    currency = "inr" if use_inr else "usd"
    region = "in" if use_inr else "global"
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE subscriptions SET plan_id=$1, currency=$2, region=$3, updated_at=now() WHERE user_id=$4",
            body.plan_id, currency, region, current_user.user_id,
        )
    invalidate_plan_cache(current_user.user_id)
    return {
        "action": "changed",
        "message": f"Plan changed to {plan_row['name']}. Prorated charges applied.",
    }


# ── Cancel subscription ────────────────────────────────────────────────────────

@router.post("/cancel")
async def cancel_subscription(
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Cancel subscription at period end. User keeps access until then."""
    settings = get_settings()
    if not settings.stripe_secret_key:
        raise HTTPException(503, detail="Billing not configured")
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    sub_row = await _get_or_create_subscription(pool, current_user.user_id)
    stripe_sub_id = sub_row["stripe_subscription_id"] if sub_row else None
    if not stripe_sub_id:
        raise HTTPException(400, detail="No active subscription to cancel")

    stripe = _get_stripe()
    stripe_sub = stripe.Subscription.modify(stripe_sub_id, cancel_at_period_end=True)
    period_end = datetime.fromtimestamp(stripe_sub["current_period_end"], tz=timezone.utc)

    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE subscriptions SET status='canceling', updated_at=now() WHERE user_id=$1",
            current_user.user_id,
        )
    invalidate_plan_cache(current_user.user_id)

    period_end_str = period_end.strftime("%B %d, %Y")
    return {
        "cancel_at": period_end.isoformat(),
        "message": f"Your plan will revert to Free on {period_end_str}. You keep access until then.",
    }


# ── Usage ──────────────────────────────────────────────────────────────────────

@router.get("/usage")
async def get_usage(current_user: TokenData = Depends(get_current_user)) -> dict:
    """Return comprehensive usage + features from the user's plan."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    sub_row = await _get_or_create_subscription(pool, current_user.user_id)
    plan = await get_plan_for_user(pool, current_user.user_id)
    month = _current_month()

    month_start = datetime.now(timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )

    async with pool.acquire() as conn:
        usage_row = await conn.fetchrow(
            "SELECT query_count, document_count FROM usage_tracking WHERE user_id=$1 AND month=$2",
            current_user.user_id, month,
        )
        doc_row = await conn.fetchrow(
            """SELECT count(*) AS n FROM documents d
               JOIN projects p ON p.id = d.project_id
               WHERE p.user_id = $1""",
            current_user.user_id,
        )
        proj_row = await conn.fetchrow(
            "SELECT count(*) AS n FROM projects WHERE user_id = $1",
            current_user.user_id,
        )
        key_row = await conn.fetchrow(
            "SELECT count(*) AS n FROM api_keys WHERE user_id = $1",
            current_user.user_id,
        )
        agentic_row = await conn.fetchrow(
            """SELECT count(*) AS n
               FROM tool_executions te
               JOIN projects p ON p.id = te.project_id
               WHERE p.user_id = $1 AND te.created_at >= $2""",
            current_user.user_id, month_start,
        )

    queries_used = int(usage_row["query_count"]) if usage_row else 0
    docs_used = int(doc_row["n"]) if doc_row else 0
    proj_used = int(proj_row["n"]) if proj_row else 0
    keys_used = int(key_row["n"]) if key_row else 0
    agentic_used = int(agentic_row["n"]) if agentic_row else 0

    def pct(used: int, limit: int) -> float:
        if limit <= 0:
            return 0.0
        return min(100.0, round(used / limit * 100, 1))

    ql = plan["query_limit"]
    dl = plan["document_limit"]
    pl = plan["project_limit"]
    kl = plan["max_api_keys"]
    al = int(plan.get("max_agentic_calls_per_month") or 0)

    if _MOCK_BILLING:
        return {
            "plan": "enterprise",
            "plan_name": "Enterprise (Mock)",
            "region": "global",
            "currency": "usd",
            "status": "active",
            "current_period_end": None,
            "usage": {
                "queries": {"used": queries_used, "limit": 999999, "percent": 0.0},
                "documents": {"used": docs_used, "limit": 999999, "percent": 0.0},
                "projects": {"used": proj_used, "limit": 999999, "percent": 0.0},
                "api_keys": {"used": keys_used, "limit": 999999, "percent": 0.0},
                "agentic_calls": {"used": agentic_used, "limit": 999999, "percent": 0.0},
            },
            "features": {
                "streaming": True, "handoff": True, "export": True,
                "remove_branding": True, "url_scraping": True, "custom_css": True,
                "allow_agentic": True, "agentic": True,
                "max_agentic_tools_per_project": 999,
                "max_agentic_calls_per_month": 999999,
                "max_file_size_mb": 500,
                "max_scrape_pages": 9999,
                "rate_limit_per_min": 9999,
                "themes": "all",
                "support": "priority",
            },
        }

    return {
        "plan": plan.get("id", "free"),
        "plan_name": plan.get("name", "Free"),
        "region": sub_row["region"] if sub_row and "region" in sub_row.keys() else "global",
        "currency": sub_row["currency"] if sub_row and "currency" in sub_row.keys() else "usd",
        "status": sub_row["status"] if sub_row else "active",
        "current_period_end": (
            sub_row["current_period_end"].isoformat()
            if sub_row and sub_row["current_period_end"] else None
        ),
        "usage": {
            "queries": {"used": queries_used, "limit": ql, "percent": pct(queries_used, ql)},
            "documents": {"used": docs_used, "limit": dl, "percent": pct(docs_used, dl)},
            "projects": {"used": proj_used, "limit": pl, "percent": pct(proj_used, pl)},
            "api_keys": {"used": keys_used, "limit": kl, "percent": pct(keys_used, kl) if kl > 0 else 0.0},
            "agentic_calls": {"used": agentic_used, "limit": al, "percent": pct(agentic_used, al)},
        },
        "features": {
            "streaming": plan["allow_streaming"],
            "handoff": plan["allow_handoff"],
            "export": plan["allow_export"],
            "remove_branding": plan["allow_remove_branding"],
            "url_scraping": plan["allow_url_scraping"],
            # Bug 2 fix: surface custom_css so the customization page can gate
            # the textarea (was only exposed in the MOCK_BILLING branch before).
            "custom_css": bool(plan.get("allow_custom_css", False)),
            "allow_agentic": plan.get("allow_agentic", False),
            "agentic": plan.get("allow_agentic", False),
            "max_agentic_tools_per_project": int(plan.get("max_agentic_tools_per_project") or 0),
            "max_agentic_calls_per_month": al,
            "max_file_size_mb": plan["max_file_size_mb"],
            "max_scrape_pages": plan["max_scrape_pages"],
            "rate_limit_per_min": plan["rate_limit_per_min"],
            "themes": plan["themes_available"],
            "support": plan["support_level"],
        },
    }


# ── Subscription status ────────────────────────────────────────────────────────

@router.get("/subscription")
async def get_subscription(current_user: TokenData = Depends(get_current_user)) -> dict:
    """Return current subscription status."""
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
        "current_period_end": (
            sub_row["current_period_end"].isoformat()
            if sub_row["current_period_end"] else None
        ),
        "stripe_customer_id": sub_row["stripe_customer_id"],
    }
