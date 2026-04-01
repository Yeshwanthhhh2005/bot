"""
Phase C: Stripe billing endpoints.

POST /api/billing/checkout     — create Stripe Checkout session
POST /api/billing/webhook      — handle Stripe webhook events (no auth, signature verified)
POST /api/billing/portal       — Stripe customer portal redirect URL
GET  /api/billing/usage        — current month usage + plan limits
GET  /api/billing/subscription — current subscription status
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from server.auth import TokenData, get_current_user
from server.config import get_settings
from server.database import get_pool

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
    """Return subscription row for user; auto-create free plan if none exists."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT s.*, p.name AS plan_name, p.query_limit, p.document_limit, p.project_limit, p.price_cents "
            "FROM subscriptions s JOIN plans p ON p.id = s.plan_id WHERE s.user_id = $1",
            user_id,
        )
        if not row:
            # Auto-create free subscription
            row = await conn.fetchrow(
                "INSERT INTO subscriptions (user_id, plan_id, status) VALUES ($1, 'free', 'active') "
                "ON CONFLICT DO NOTHING RETURNING *",
                user_id,
            )
            if row:
                row = await conn.fetchrow(
                    "SELECT s.*, p.name AS plan_name, p.query_limit, p.document_limit, p.project_limit, p.price_cents "
                    "FROM subscriptions s JOIN plans p ON p.id = s.plan_id WHERE s.user_id = $1",
                    user_id,
                )
    return row


class CheckoutIn(BaseModel):
    plan_id: str
    success_url: str
    cancel_url: str


@router.post("/checkout")
async def create_checkout(
    body: CheckoutIn,
    current_user: TokenData = Depends(get_current_user),
) -> dict:
    """Create a Stripe Checkout session and return the URL."""
    settings = get_settings()
    if not settings.stripe_secret_key:
        raise HTTPException(503, detail="Billing not configured")
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    # Get plan stripe_price_id
    async with pool.acquire() as conn:
        plan = await conn.fetchrow("SELECT stripe_price_id, name FROM plans WHERE id = $1 AND active = TRUE", body.plan_id)
    if not plan or not plan["stripe_price_id"]:
        raise HTTPException(400, detail="Invalid plan or no Stripe price configured")

    stripe = _get_stripe()
    # Get or create stripe customer
    sub_row = await _get_or_create_subscription(pool, current_user.user_id)
    customer_id = sub_row["stripe_customer_id"] if sub_row else None

    if not customer_id:
        customer = stripe.Customer.create(email=current_user.email, metadata={"user_id": str(current_user.user_id)})
        customer_id = customer.id
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE subscriptions SET stripe_customer_id = $1 WHERE user_id = $2",
                customer_id, current_user.user_id,
            )

    session = stripe.checkout.Session.create(
        customer=customer_id,
        payment_method_types=["card"],
        line_items=[{"price": plan["stripe_price_id"], "quantity": 1}],
        mode="subscription",
        success_url=body.success_url,
        cancel_url=body.cancel_url,
        metadata={"user_id": str(current_user.user_id), "plan_id": body.plan_id},
    )
    return {"url": session.url}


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

    if event["type"] in ("customer.subscription.created", "customer.subscription.updated"):
        sub = event["data"]["object"]
        user_id_str = sub.get("metadata", {}).get("user_id")
        if not user_id_str:
            # Try to find user by customer
            async with pool.acquire() as conn:
                row = await conn.fetchrow("SELECT user_id FROM subscriptions WHERE stripe_customer_id = $1", sub["customer"])
            if row:
                user_id_str = str(row["user_id"])
        if user_id_str:
            plan_id = sub.get("metadata", {}).get("plan_id", "free")
            start = datetime.fromtimestamp(sub["current_period_start"], tz=timezone.utc)
            end = datetime.fromtimestamp(sub["current_period_end"], tz=timezone.utc)
            async with pool.acquire() as conn:
                await conn.execute(
                    """UPDATE subscriptions SET stripe_subscription_id=$1, stripe_customer_id=$2,
                       plan_id=$3, status=$4, current_period_start=$5, current_period_end=$6, updated_at=now()
                       WHERE user_id=$7""",
                    sub["id"], sub["customer"], plan_id, sub["status"], start, end, UUID(user_id_str),
                )

    elif event["type"] == "customer.subscription.deleted":
        sub = event["data"]["object"]
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE subscriptions SET plan_id='free', status='canceled', stripe_subscription_id=NULL, updated_at=now() "
                "WHERE stripe_subscription_id=$1",
                sub["id"],
            )

    elif event["type"] == "checkout.session.completed":
        session = event["data"]["object"]
        user_id_str = session.get("metadata", {}).get("user_id")
        plan_id = session.get("metadata", {}).get("plan_id", "free")
        stripe_sub_id = session.get("subscription")
        customer_id = session.get("customer")
        if user_id_str and stripe_sub_id:
            async with pool.acquire() as conn:
                await conn.execute(
                    """UPDATE subscriptions
                       SET stripe_subscription_id=$1, stripe_customer_id=$2,
                           plan_id=$3, status='active', updated_at=now()
                       WHERE user_id=$4""",
                    stripe_sub_id, customer_id, plan_id, UUID(user_id_str),
                )

    elif event["type"] == "invoice.payment_failed":
        invoice = event["data"]["object"]
        customer_id = invoice.get("customer")
        subscription_id = invoice.get("subscription")
        logger.warning(
            "invoice.payment_failed: customer=%s subscription=%s attempt=%s",
            customer_id,
            subscription_id,
            invoice.get("attempt_count"),
        )
        # Mark subscription as past_due so the app can surface a warning to the user
        if subscription_id:
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE subscriptions SET status='past_due', updated_at=now() "
                    "WHERE stripe_subscription_id=$1",
                    subscription_id,
                )

    return {"ok": True}


@router.post("/portal")
async def billing_portal(
    return_url: str,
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


@router.get("/usage")
async def get_usage(current_user: TokenData = Depends(get_current_user)) -> dict:
    """Return current month usage counts and plan limits."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    sub_row = await _get_or_create_subscription(pool, current_user.user_id)
    month = _current_month()
    async with pool.acquire() as conn:
        usage = await conn.fetchrow(
            "SELECT query_count, document_count FROM usage_tracking WHERE user_id=$1 AND month=$2",
            current_user.user_id, month,
        )
    return {
        "month": month,
        "query_count": usage["query_count"] if usage else 0,
        "document_count": usage["document_count"] if usage else 0,
        "query_limit": sub_row["query_limit"] if sub_row else 500,
        "document_limit": sub_row["document_limit"] if sub_row else 5,
        "project_limit": sub_row["project_limit"] if sub_row else 1,
        "plan": sub_row["plan_name"] if sub_row else "Free",
        "plan_id": sub_row["plan_id"] if sub_row else "free",
    }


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
        "current_period_end": sub_row["current_period_end"].isoformat() if sub_row["current_period_end"] else None,
        "stripe_customer_id": sub_row["stripe_customer_id"],
    }
