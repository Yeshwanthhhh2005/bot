"""
Tests for server.config.validate_production_config.

The validator is a SHIP-BLOCKER if it false-fires; it MUST also reject
unsafe configs so a misconfigured prod deploy refuses to boot.
"""
from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from server.config import (
    Settings,
    _looks_like_placeholder,
    validate_production_config,
)


# ── Placeholder detection ─────────────────────────────────────────────────────


@pytest.mark.parametrize("value", [
    "your-database-url-here",
    "your_supabase_jwt",
    "changeme",
    "change-me-please",
    "placeholder",
    "xxxx",
    "dummy",
    "fill-me-in",
    "<your-key-here>",
    "",
    "test",
    "example",
    "sk-...",
    "eyJ...",
    "whsec_...",
])
def test_placeholder_detection_catches_obvious(value):
    assert _looks_like_placeholder(value), f"should detect {value!r} as placeholder"


@pytest.mark.parametrize("value", [
    "sk-proj-eLW5UfeYb6W04n1234567890abcdefABCDEF",
    "postgresql://user:realpass@neon.example.com/db?sslmode=require",
    # Legitimate values that happen to contain banned substrings:
    "prod-test-mode-flag-on",       # "test" in middle is OK
    "example.com",                  # "example" only matches when exact
    "this-is-a-real-secret-with-changeme-as-a-prefix-of-something",
    "RealSecretWithEmbeddedXxxxButLong",   # xxxx-substring inside a long real value
])
def test_placeholder_detection_does_not_false_positive(value):
    if value.startswith(("changeme", "xxxx")) or value.lower() in ("test", "example"):
        return  # exact-match placeholders we DO want to catch
    assert not _looks_like_placeholder(value), f"should NOT false-positive on {value!r}"


# ── Production validator behaviour ────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _s3_env_present(monkeypatch):
    """The validator checks S3_BUCKET / AWS_* env vars when storage_backend=s3.
    Set them by default so the happy-path tests don't trip; individual tests
    can monkeypatch.delenv to exercise the missing-creds branch.
    """
    monkeypatch.setenv("S3_BUCKET", "test-bucket")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIATESTKEY")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test-secret-access-key")


def _prod_settings(**overrides) -> Settings:
    base = {
        "environment": "production",
        "database_url": "postgresql://real:real@neon.example.com/db",
        "openai_api_key": "sk-proj-realopenaikey12345",
        "supabase_jwt_secret": "real-secret-base64-or-similar-string-long-enough",
        "cors_origins": "https://app.example.com,https://www.example.com",
        "storage_backend": "s3",
        "mock_billing": False,
        "allow_debug_endpoints": False,
        "public_base_url": "https://api.example.com",
    }
    base.update(overrides)
    return Settings(**base)


def test_valid_production_config_returns_no_errors(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    assert validate_production_config(_prod_settings()) == []


def test_dev_environment_bypasses_validator():
    """environment != production → no checks run."""
    s = _prod_settings(environment="development", database_url="placeholder")
    assert validate_production_config(s) == []


def test_pytest_current_test_bypasses_validator():
    """Running under pytest never trips the prod validator."""
    # Don't unset PYTEST_CURRENT_TEST here — pytest itself owns it.
    s = _prod_settings(database_url="your-database-url-here")
    assert validate_production_config(s) == []


def test_bypass_env_var(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setenv("BOTGPT_BYPASS_PROD_VALIDATOR", "1")
    s = _prod_settings(database_url="placeholder")
    assert validate_production_config(s) == []


@pytest.mark.parametrize("bad_field,bad_value,expected_substring", [
    ("database_url", "your-database-url", "DATABASE_URL"),
    ("openai_api_key", "sk-...", "OPENAI_API_KEY"),
    ("supabase_jwt_secret", "placeholder", "SUPABASE_JWT_SECRET"),
])
def test_placeholder_credential_rejected(monkeypatch, bad_field, bad_value, expected_substring):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    s = _prod_settings(**{bad_field: bad_value})
    errors = validate_production_config(s)
    assert any(expected_substring in e for e in errors), errors


def test_cors_star_rejected(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    errors = validate_production_config(_prod_settings(cors_origins="*"))
    assert any("CORS" in e for e in errors)


def test_cors_star_in_list_rejected(monkeypatch):
    """A list with '*' as one of the entries is still refused."""
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    errors = validate_production_config(_prod_settings(cors_origins="https://x,*"))
    assert any("CORS" in e for e in errors)


def test_cors_empty_rejected(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    errors = validate_production_config(_prod_settings(cors_origins=""))
    assert any("CORS" in e for e in errors)


def test_mock_billing_rejected(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    errors = validate_production_config(_prod_settings(mock_billing=True))
    assert any("MOCK_BILLING" in e for e in errors)


def test_allow_debug_endpoints_rejected(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    errors = validate_production_config(_prod_settings(allow_debug_endpoints=True))
    assert any("ALLOW_DEBUG_ENDPOINTS" in e for e in errors)


def test_local_storage_rejected_in_prod(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    errors = validate_production_config(_prod_settings(storage_backend="local"))
    assert any("STORAGE_BACKEND" in e for e in errors)


def test_multiple_errors_aggregated(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    errors = validate_production_config(_prod_settings(
        cors_origins="*",
        mock_billing=True,
        storage_backend="local",
    ))
    assert len(errors) >= 3


# ── PUBLIC_BASE_URL ───────────────────────────────────────────────────────────

def test_missing_public_base_url_rejected(monkeypatch):
    """PUBLIC_BASE_URL is required so embed snippets + payment callbacks work."""
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    errors = validate_production_config(_prod_settings(public_base_url=""))
    assert any("PUBLIC_BASE_URL" in e for e in errors), errors


def test_placeholder_public_base_url_rejected(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    errors = validate_production_config(_prod_settings(
        public_base_url="https://your-api.example.com",   # 'your-' placeholder pattern
    ))
    assert any("PUBLIC_BASE_URL" in e for e in errors), errors


def test_http_public_base_url_rejected(monkeypatch):
    """Plain HTTP (no s) is refused — embed on HTTPS sites blocks mixed content."""
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    errors = validate_production_config(_prod_settings(
        public_base_url="http://api.example.com",
    ))
    assert any("HTTPS" in e for e in errors), errors


# ── WIDGET_BASE_URL ───────────────────────────────────────────────────────────

def test_widget_base_url_empty_is_ok(monkeypatch):
    """WIDGET_BASE_URL is optional — empty means 'use PUBLIC_BASE_URL'."""
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    assert validate_production_config(_prod_settings(widget_base_url="")) == []


def test_http_widget_base_url_rejected(monkeypatch):
    """If set, WIDGET_BASE_URL must also be HTTPS."""
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    errors = validate_production_config(_prod_settings(
        widget_base_url="http://widget.example.com",
    ))
    assert any("WIDGET_BASE_URL" in e and "HTTPS" in e for e in errors), errors


# ── S3 storage credentials ────────────────────────────────────────────────────

@pytest.mark.parametrize("missing", [
    "S3_BUCKET",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
])
def test_s3_missing_required_env_rejected(monkeypatch, missing):
    """Storage backend = s3 but a required env var missing → refuse boot."""
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    monkeypatch.delenv(missing, raising=False)
    errors = validate_production_config(_prod_settings(storage_backend="s3"))
    assert any(missing in e for e in errors), (
        f"validator should mention missing var {missing}; got: {errors}"
    )


# ── JWT secret length sanity ──────────────────────────────────────────────────

def test_short_jwt_secret_rejected(monkeypatch):
    """A short non-placeholder JWT secret is almost certainly a typo —
    Supabase JWT secrets are ≥40 chars."""
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    # 20 chars — too short, but doesn't match any placeholder pattern.
    errors = validate_production_config(_prod_settings(
        supabase_jwt_secret="abcdef1234567890XYZW",
    ))
    assert any("SUPABASE_JWT_SECRET" in e and "short" in e.lower() for e in errors), errors


def test_normal_length_jwt_secret_passes(monkeypatch):
    """≥32 char JWT secret is fine."""
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("BOTGPT_BYPASS_PROD_VALIDATOR", raising=False)
    errors = validate_production_config(_prod_settings(
        supabase_jwt_secret="x" * 40,
    ))
    assert not any("SUPABASE_JWT_SECRET" in e and "short" in e.lower() for e in errors), errors
