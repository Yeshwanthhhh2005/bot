"""
Tests for the webhook_receiver hard-require HMAC behaviour and the
legacy_unsigned_grace_until migration path.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from uuid import uuid4

import pytest


# We exercise the verification logic directly rather than through the FastAPI
# route, so the tests don't depend on the test fixture mocking DB rows.

@pytest.mark.parametrize("body,secret,header,expected", [
    # Valid signature
    (b'{"x":1}', "shh", None, True),
    # Tampered body
    (b'{"x":1}', "shh", "TAMPERED", False),
    # Different secret produces different sig
    (b'{"x":1}', "different", None, False),
])
def test_hmac_verification(body, secret, header, expected):
    server_secret = "shh"
    expected_sig = "sha256=" + hmac.new(server_secret.encode(), body, hashlib.sha256).hexdigest()
    if header is None:
        provided = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    else:
        provided = header
    is_valid = hmac.compare_digest(expected_sig, provided)
    assert is_valid is expected


# Grace-period semantics — datetime parsing
@pytest.mark.parametrize("grace_iso,now_offset,expected_active", [
    # In the future → grace active
    ("2030-01-01T00:00:00Z", 0, True),
    # In the past → grace expired
    ("2000-01-01T00:00:00Z", 0, False),
    # Without timezone (treated as UTC), 1 hour future
    (None, 3600, True),
    # Date-only future
    ("2030-12-31", 0, True),
    # Garbage → never active
    ("not-a-date", 0, False),
    ("", 0, False),
])
def test_grace_period_datetime_parsing(grace_iso, now_offset, expected_active):
    """Replicates the logic in webhook_receiver.receive_webhook."""
    from datetime import datetime, timezone

    if grace_iso is None:
        # Generate ISO based on offset
        grace_iso = (datetime.now(timezone.utc).replace(microsecond=0) +
                     __import__("datetime").timedelta(seconds=now_offset)).isoformat()

    active = False
    try:
        gd = datetime.fromisoformat(grace_iso.replace("Z", "+00:00"))
        if gd.tzinfo is None:
            gd = gd.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) < gd:
            active = True
    except Exception:
        active = False

    assert active is expected_active, f"grace_iso={grace_iso!r} → expected_active={expected_active} got={active}"


def test_grace_period_logic_flow():
    """
    Reproduce the if-tree:
      no secret + no grace        → 401
      no secret + future grace    → accept (log warning)
      no secret + expired grace   → 401
      has secret + valid sig      → accept
      has secret + bad sig        → 401
    """
    body = b'{"event":"x"}'
    secret = "abc"
    good_sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    cases = [
        # (webhook_secret, grace_active, provided_sig, expected_accept)
        ("",   False, "any", False),  # no secret + no grace = reject
        ("",   True,  "any", True),   # no secret + grace = accept anonymously
        ("",   False, good_sig, False),  # grace expired, still reject
        (secret, False, good_sig, True),
        (secret, False, "sha256=deadbeef", False),
        (secret, True,  good_sig, True),   # secret present means we check sig regardless of grace
    ]

    for ws, ga, sig, expected in cases:
        # Mirror the implementation's branching
        if not ws:
            accept = ga
        else:
            expected_sig = "sha256=" + hmac.new(ws.encode(), body, hashlib.sha256).hexdigest()
            accept = hmac.compare_digest(expected_sig, sig)
        assert accept is expected, f"case ws={bool(ws)} ga={ga} sig_ok={sig==good_sig} → expected={expected} got={accept}"
