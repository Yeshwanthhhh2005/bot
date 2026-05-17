"""
Tests for the widget identity-JWT verifier in
server.routes.widget_public._verify_identity_jwt.

Verified properties (post-hardening):
  - HS256-only (rejects alg=none, alg=RS256)
  - exp required + must be in the future
  - iat required + must NOT be in the future (allowing 60s clock skew)
  - exp - iat MUST be <= 15 min (short-lived tokens only)
  - nbf optional + must NOT be in the future
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import pytest

from server.routes.widget_public import _verify_identity_jwt

SECRET = "test-identity-secret-keep-it-secret"


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _make_token(payload: dict, *, alg: str = "HS256", secret: str = SECRET) -> str:
    header = _b64(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    pl = _b64(json.dumps(payload).encode())
    signing_input = f"{header}.{pl}".encode()
    if alg == "HS256":
        sig = hmac.new(secret.encode(), signing_input, hashlib.sha256).digest()
    else:
        sig = b"\x00" * 32  # garbage signature for negative tests
    return f"{header}.{pl}.{_b64(sig)}"


# ── Happy path ────────────────────────────────────────────────────────────────


def test_valid_short_lived_token_accepted():
    now = int(time.time())
    token = _make_token({"sub": "u1", "email": "a@b", "iat": now, "exp": now + 300})
    payload = _verify_identity_jwt(token, SECRET)
    assert payload is not None
    assert payload["sub"] == "u1"


# ── Algorithm confusion ───────────────────────────────────────────────────────


def test_alg_none_rejected():
    token = _make_token({"sub": "u1", "iat": int(time.time()), "exp": int(time.time()) + 60}, alg="none")
    assert _verify_identity_jwt(token, SECRET) is None


def test_alg_rs256_rejected():
    token = _make_token({"sub": "u1", "iat": int(time.time()), "exp": int(time.time()) + 60}, alg="RS256")
    assert _verify_identity_jwt(token, SECRET) is None


# ── Signature ─────────────────────────────────────────────────────────────────


def test_bad_signature_rejected():
    token = _make_token({"sub": "u1", "iat": int(time.time()), "exp": int(time.time()) + 60})
    # Flip a byte in the signature
    parts = token.split(".")
    parts[2] = parts[2][:-2] + ("AA" if parts[2][-2:] != "AA" else "BB")
    bad = ".".join(parts)
    assert _verify_identity_jwt(bad, SECRET) is None


def test_wrong_secret_rejected():
    now = int(time.time())
    token = _make_token({"sub": "u1", "iat": now, "exp": now + 60})
    assert _verify_identity_jwt(token, "different-secret") is None


# ── Required claims ──────────────────────────────────────────────────────────


def test_missing_exp_rejected():
    """exp is required."""
    token = _make_token({"sub": "u1", "iat": int(time.time())})
    assert _verify_identity_jwt(token, SECRET) is None


def test_missing_iat_rejected():
    """iat is required so we can enforce max lifetime."""
    token = _make_token({"sub": "u1", "exp": int(time.time()) + 60})
    assert _verify_identity_jwt(token, SECRET) is None


# ── Time-based checks ────────────────────────────────────────────────────────


def test_expired_token_rejected():
    now = int(time.time())
    token = _make_token({"sub": "u1", "iat": now - 1000, "exp": now - 500})
    assert _verify_identity_jwt(token, SECRET) is None


def test_future_iat_rejected():
    now = int(time.time())
    # iat 5 min in the future — beyond the 60s clock-skew tolerance
    token = _make_token({"sub": "u1", "iat": now + 300, "exp": now + 600})
    assert _verify_identity_jwt(token, SECRET) is None


def test_long_lived_token_rejected():
    """exp - iat > 15 min must be refused (no permanent tokens)."""
    now = int(time.time())
    token = _make_token({"sub": "u1", "iat": now, "exp": now + 3600})  # 1h
    assert _verify_identity_jwt(token, SECRET) is None


def test_at_max_lifetime_accepted():
    """Exactly at the 15-min cap should still pass."""
    now = int(time.time())
    token = _make_token({"sub": "u1", "iat": now, "exp": now + 15 * 60})
    assert _verify_identity_jwt(token, SECRET) is not None


def test_nbf_in_future_rejected():
    now = int(time.time())
    token = _make_token({
        "sub": "u1", "iat": now, "nbf": now + 600, "exp": now + 700,
    })
    assert _verify_identity_jwt(token, SECRET) is None


def test_nbf_in_past_accepted():
    now = int(time.time())
    token = _make_token({
        "sub": "u1", "iat": now - 30, "nbf": now - 30, "exp": now + 60,
    })
    assert _verify_identity_jwt(token, SECRET) is not None


# ── Malformed ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("token", [
    "not.a.jwt",
    "only.two",
    "garbage",
    "",
    "...",
])
def test_malformed_token_rejected(token):
    assert _verify_identity_jwt(token, SECRET) is None
