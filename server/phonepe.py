"""PhonePe Standard Checkout (PG) integration.

PhonePe doesn't ship an official Python SDK; their "PG Standard Checkout"
API is straightforward enough to call directly. Reference:
https://developer.phonepe.com/v1/reference/pay-api

Auth model:
  * Every request is a base64-encoded JSON body in ``request``.
  * X-VERIFY = SHA256(base64Body + apiPath + saltKey) + "###" + saltIndex
  * Callback (S2S webhook) sends the same envelope back; checksum is
    SHA256(base64Body + saltKey) + "###" + saltIndex (no apiPath).

Endpoints used:
  * Sandbox: https://api-preprod.phonepe.com/apis/pg-sandbox
  * Production: https://api.phonepe.com/apis/hermes

This module only knows how to (a) initiate a payment and (b) verify an
incoming callback. The route layer (``routes/billing.py``) ties those into
the transactions table.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
from typing import Any

import httpx

from server.config import get_settings

logger = logging.getLogger(__name__)


_SANDBOX_BASE = "https://api-preprod.phonepe.com/apis/pg-sandbox"
_PROD_BASE = "https://api.phonepe.com/apis/hermes"

_PAY_PATH = "/pg/v1/pay"
_STATUS_PATH = "/pg/v1/status"


class PhonePeError(RuntimeError):
    """Raised when PhonePe returns a non-success status or signature fails."""


def _base_url() -> str:
    s = get_settings()
    return _PROD_BASE if s.phonepe_env == "production" else _SANDBOX_BASE


def _sign(body_b64: str, path_suffix: str) -> str:
    """Compute the X-VERIFY header for an outbound request."""
    s = get_settings()
    digest = hashlib.sha256(
        (body_b64 + path_suffix + s.phonepe_salt_key).encode("utf-8")
    ).hexdigest()
    return f"{digest}###{s.phonepe_salt_index}"


def verify_callback_signature(body_b64: str, x_verify: str) -> bool:
    """Verify the S2S callback's X-VERIFY header.

    The callback signature uses ``sha256(body + saltKey) + "###" + saltIndex``
    — no path component, unlike outbound requests.
    """
    if not x_verify or "###" not in x_verify:
        return False
    s = get_settings()
    expected = hashlib.sha256(
        (body_b64 + s.phonepe_salt_key).encode("utf-8")
    ).hexdigest()
    received = x_verify.split("###", 1)[0]
    # Constant-time compare to avoid timing oracles on the digest.
    import hmac
    return hmac.compare_digest(expected, received)


def decode_callback_payload(body_b64: str) -> dict[str, Any]:
    """Decode the base64 JSON envelope PhonePe sends on a callback."""
    try:
        raw = base64.b64decode(body_b64).decode("utf-8")
        return json.loads(raw)
    except Exception as e:
        raise PhonePeError(f"Failed to decode PhonePe callback body: {e}") from e


async def initiate_payment(
    *,
    merchant_transaction_id: str,
    amount_paise: int,
    user_id: str,
    redirect_url: str,
    callback_url: str,
    mobile_number: str | None = None,
    payment_instrument: str = "PAY_PAGE",
) -> dict[str, Any]:
    """Create a PhonePe payment and return the redirect URL.

    ``payment_instrument`` is one of:
        PAY_PAGE  — hosted checkout (default, easiest)
        UPI_INTENT — direct UPI intent (mobile-only)
        UPI_COLLECT — UPI collect request (requires VPA)

    Returns the PhonePe response dict; ``data.instrumentResponse.redirectInfo.url``
    is the URL we redirect the browser to.
    """
    s = get_settings()
    if not s.phonepe_merchant_id or not s.phonepe_salt_key:
        raise PhonePeError("PhonePe credentials not configured")

    payload: dict[str, Any] = {
        "merchantId": s.phonepe_merchant_id,
        "merchantTransactionId": merchant_transaction_id,
        "merchantUserId": str(user_id),
        "amount": amount_paise,
        "redirectUrl": redirect_url,
        "redirectMode": "REDIRECT",
        "callbackUrl": callback_url,
        "paymentInstrument": {"type": payment_instrument},
    }
    if mobile_number:
        payload["mobileNumber"] = mobile_number

    body_b64 = base64.b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("utf-8")
    x_verify = _sign(body_b64, _PAY_PATH)
    url = _base_url() + _PAY_PATH

    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.post(
            url,
            json={"request": body_b64},
            headers={
                "Content-Type": "application/json",
                "X-VERIFY": x_verify,
                "accept": "application/json",
            },
        )
    try:
        data = r.json()
    except Exception:
        raise PhonePeError(f"PhonePe returned non-JSON ({r.status_code}): {r.text[:200]}")

    if not data.get("success"):
        raise PhonePeError(f"PhonePe rejected payment init: {data.get('code')} — {data.get('message')}")
    return data


async def fetch_status(merchant_transaction_id: str) -> dict[str, Any]:
    """Server-to-server status check for a PhonePe transaction.

    Always call this from the callback handler before crediting queries — the
    S2S callback can be spoofed if the signature check fails open, so the
    status check is the second line of defence.
    """
    s = get_settings()
    if not s.phonepe_merchant_id or not s.phonepe_salt_key:
        raise PhonePeError("PhonePe credentials not configured")

    path = f"{_STATUS_PATH}/{s.phonepe_merchant_id}/{merchant_transaction_id}"
    digest = hashlib.sha256(
        (path + s.phonepe_salt_key).encode("utf-8")
    ).hexdigest()
    x_verify = f"{digest}###{s.phonepe_salt_index}"

    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.get(
            _base_url() + path,
            headers={
                "Content-Type": "application/json",
                "X-VERIFY": x_verify,
                "X-MERCHANT-ID": s.phonepe_merchant_id,
                "accept": "application/json",
            },
        )
    try:
        data = r.json()
    except Exception:
        raise PhonePeError(f"PhonePe status check returned non-JSON ({r.status_code}): {r.text[:200]}")
    return data
