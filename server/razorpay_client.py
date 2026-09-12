"""Razorpay gateway client + signature helpers (INR only).

Razorpay is currently the sole live payment gateway. This module wraps the
(synchronous) ``razorpay`` SDK in threadpool calls so the async request path
never blocks, and centralises the three HMAC-SHA256 signature checks Razorpay
uses:

* order payment       — ``HMAC(order_id + "|" + payment_id)``
* subscription payment — ``HMAC(payment_id + "|" + subscription_id)``   (note: order reversed)
* webhook              — ``HMAC(raw_request_body)`` with the webhook secret

All amounts are in paise (₹1 = 100 paise).
"""
from __future__ import annotations

import hashlib
import hmac
import logging

from fastapi.concurrency import run_in_threadpool

from server.config import get_settings

logger = logging.getLogger(__name__)

# Razorpay subscriptions require a finite cycle count. 120 monthly cycles
# (10 years) is effectively "until cancelled" for our purposes.
SUBSCRIPTION_TOTAL_COUNT = 120

_client = None


class RazorpayError(Exception):
    """Raised for configuration or API failures from Razorpay."""


def is_configured() -> bool:
    s = get_settings()
    return bool(s.razorpay_key_id and s.razorpay_key_secret)


def public_key_id() -> str:
    """The key id is public — it's sent to the browser for Razorpay checkout."""
    return get_settings().razorpay_key_id


def _get_client():
    global _client
    settings = get_settings()
    if not settings.razorpay_key_id or not settings.razorpay_key_secret:
        raise RazorpayError("Razorpay not configured")
    if _client is None:
        try:
            import razorpay
        except ImportError as e:  # pragma: no cover
            raise RazorpayError("razorpay SDK not installed") from e
        _client = razorpay.Client(
            auth=(settings.razorpay_key_id, settings.razorpay_key_secret)
        )
        _client.set_app_details({"title": "BotPlexus", "version": "1.0"})
    return _client


# ── API calls (run off the event loop) ─────────────────────────────────────────

async def create_order(amount_paise: int, receipt: str, notes: dict) -> dict:
    """Create a one-time Order (used for top-ups). Auto-captures on payment."""
    client = _get_client()
    try:
        return await run_in_threadpool(
            lambda: client.order.create({
                "amount": int(amount_paise),
                "currency": "INR",
                "receipt": receipt[:40],
                "payment_capture": 1,
                "notes": notes,
            })
        )
    except Exception as e:  # noqa: BLE001
        logger.exception("razorpay create_order failed: %s", e)
        raise RazorpayError(str(e)) from e


async def create_plan(name: str, amount_paise: int, notes: dict) -> str:
    """Create a monthly Razorpay Plan and return its id."""
    client = _get_client()
    try:
        plan = await run_in_threadpool(
            lambda: client.plan.create({
                "period": "monthly",
                "interval": 1,
                "item": {"name": name, "amount": int(amount_paise), "currency": "INR"},
                "notes": notes,
            })
        )
        return plan["id"]
    except Exception as e:  # noqa: BLE001
        logger.exception("razorpay create_plan failed: %s", e)
        raise RazorpayError(str(e)) from e


async def create_or_fetch_customer(
    *, email: str, name: str | None = None, contact: str | None = None
) -> str:
    """Return a Razorpay Customer id for this buyer, creating one if needed.

    ``fail_existing: 0`` makes Razorpay return the EXISTING customer instead of
    erroring when one already matches the email/contact, so this is safe to call
    on every checkout without tracking the id ourselves.

    Why this exists: a Subscription created without a customer_id ends up with
    ``customer_id: None``, and the UPI-Autopay mandate token minted at checkout
    then has no customer to attach to. Razorpay charges the first invoice, finds
    it cannot schedule a second (``charge_at: None``), and cancels the
    subscription minutes later — which is exactly what happened to
    sub_TIuAQUo9aaZqqR and sub_SvW9wgL3QZsAGX (both: paid_count=1,
    auth_attempts=0, cancelled within the hour).
    """
    client = _get_client()
    payload: dict = {"email": email, "fail_existing": 0}
    if name:
        payload["name"] = name
    if contact:
        payload["contact"] = contact
    try:
        cust = await run_in_threadpool(lambda: client.customer.create(payload))
        return cust["id"]
    except Exception as e:  # noqa: BLE001
        logger.exception("razorpay create_or_fetch_customer failed: %s", e)
        raise RazorpayError(str(e)) from e


async def create_subscription(
    plan_id: str,
    notes: dict,
    *,
    total_count: int = SUBSCRIPTION_TOTAL_COUNT,
    customer_id: str | None = None,
    email: str | None = None,
    contact: str | None = None,
) -> dict:
    """Create a Subscription against a Razorpay Plan.

    The returned object's id is passed to Razorpay checkout, where the customer
    authorises the mandate (UPI Autopay / card). The first charge and every
    renewal then fire a ``subscription.charged`` webhook.

    ``customer_id`` is REQUIRED in practice for recurring to survive: without it
    the mandate token is orphaned and Razorpay cancels the subscription right
    after the first charge (see create_or_fetch_customer). ``notify_info`` lets
    Razorpay send the RBI-mandated pre-debit notification 24h before each
    renewal — UPI Autopay debits are rejected without it.
    """
    client = _get_client()
    payload: dict = {
        "plan_id": plan_id,
        "total_count": total_count,
        "customer_notify": 1,
        "notes": notes,
    }
    if customer_id:
        payload["customer_id"] = customer_id
    notify_info = {}
    if email:
        notify_info["notify_email"] = email
    if contact:
        notify_info["notify_phone"] = contact
    if notify_info:
        payload["notify_info"] = notify_info
    try:
        return await run_in_threadpool(lambda: client.subscription.create(payload))
    except Exception as e:  # noqa: BLE001
        logger.exception("razorpay create_subscription failed: %s", e)
        raise RazorpayError(str(e)) from e


async def fetch_subscription(subscription_id: str) -> dict:
    client = _get_client()
    try:
        return await run_in_threadpool(lambda: client.subscription.fetch(subscription_id))
    except Exception as e:  # noqa: BLE001
        logger.exception("razorpay fetch_subscription failed: %s", e)
        raise RazorpayError(str(e)) from e


async def cancel_subscription(subscription_id: str, *, at_cycle_end: bool = False) -> dict:
    client = _get_client()
    try:
        return await run_in_threadpool(
            lambda: client.subscription.cancel(
                subscription_id, {"cancel_at_cycle_end": 1 if at_cycle_end else 0}
            )
        )
    except Exception as e:  # noqa: BLE001
        logger.exception("razorpay cancel_subscription failed: %s", e)
        raise RazorpayError(str(e)) from e


# ── Signature verification ──────────────────────────────────────────────────────

def _sign(payload: str) -> str:
    secret = get_settings().razorpay_key_secret
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def verify_order_signature(order_id: str, payment_id: str, signature: str) -> bool:
    """Verify a one-time order payment (checkout handler callback)."""
    if not (order_id and payment_id and signature):
        return False
    return hmac.compare_digest(_sign(f"{order_id}|{payment_id}"), signature)


def verify_subscription_signature(payment_id: str, subscription_id: str, signature: str) -> bool:
    """Verify a subscription authorization payment (checkout handler callback).

    NB: Razorpay concatenates payment_id|subscription_id here — the OPPOSITE
    order from one-time orders. Getting this backwards silently fails every
    verification, so it's isolated in its own helper.
    """
    if not (payment_id and subscription_id and signature):
        return False
    return hmac.compare_digest(_sign(f"{payment_id}|{subscription_id}"), signature)


def verify_webhook_signature(raw_body: bytes, signature: str) -> bool:
    """Verify the X-Razorpay-Signature header against the webhook secret."""
    secret = get_settings().razorpay_webhook_secret
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)
