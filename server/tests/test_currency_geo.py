"""
Tests for the geographical currency detection added in the 2026-05-26 audit.

Covers:
  - server/currency.py   — country→currency mapping, USD conversion, gateway routing
  - server/geo.py        — CDN header trust, private-IP rejection, cache TTL
"""
from __future__ import annotations

import time
from unittest.mock import MagicMock

import pytest

from server.currency import (
    DEFAULT_CURRENCY,
    convert_usd_cents,
    country_from_legacy_region,
    currency_for_country,
    currency_info,
    format_price,
)
from server.geo import _cache, _cache_get, _cache_set, _client_ip, _country_from_headers


# ── currency mapping ──────────────────────────────────────────────────────────

class TestCurrencyMapping:
    def test_india_routes_to_inr_phonepe(self):
        info = currency_for_country("IN")
        assert info.code == "inr"
        assert info.gateway == "phonepe"
        assert info.has_native_price is True

    def test_us_routes_to_usd_stripe(self):
        info = currency_for_country("US")
        assert info.code == "usd"
        assert info.gateway == "stripe"
        assert info.has_native_price is False

    @pytest.mark.parametrize("country", ["DE", "FR", "ES", "IT", "NL", "GR"])
    def test_eurozone_countries_route_to_eur_stripe(self, country):
        info = currency_for_country(country)
        assert info.code == "eur"
        assert info.gateway == "stripe"

    def test_uk_routes_to_gbp(self):
        assert currency_for_country("GB").code == "gbp"

    def test_uae_routes_to_aed(self):
        assert currency_for_country("AE").code == "aed"

    @pytest.mark.parametrize("country,expected", [
        ("SG", "sgd"), ("AU", "aud"), ("CA", "cad"),
    ])
    def test_apac_countries(self, country, expected):
        assert currency_for_country(country).code == expected

    @pytest.mark.parametrize("country", ["ZZ", "XX", "  ", "qq", None, ""])
    def test_unknown_country_falls_back_to_usd(self, country):
        info = currency_for_country(country)
        assert info.code == DEFAULT_CURRENCY
        assert info.gateway == "stripe"

    def test_lowercase_country_code_normalised(self):
        assert currency_for_country("in").code == "inr"
        assert currency_for_country("de").code == "eur"


# ── USD conversion ────────────────────────────────────────────────────────────

class TestConversion:
    def test_zero_returns_zero(self):
        eur = currency_for_country("DE")
        assert convert_usd_cents(0, eur) == 0

    def test_negative_returns_zero(self):
        eur = currency_for_country("DE")
        assert convert_usd_cents(-100, eur) == 0

    def test_five_dollars_to_euros(self):
        # $5 × 0.92 = €4.60 = 460 cents
        eur = currency_for_country("DE")
        assert convert_usd_cents(500, eur) == 460

    def test_twentyfive_dollars_to_aed(self):
        # $25 × 3.67 = د.إ91.75 = 9175 fils
        aed = currency_for_country("AE")
        assert convert_usd_cents(2500, aed) == 9175

    def test_rounds_up_to_next_minor_unit(self):
        # A tiny amount that would otherwise round down to zero
        gbp = currency_for_country("GB")
        # $0.01 × 0.79 = £0.0079 → rounds to 1 pence (never to zero)
        assert convert_usd_cents(1, gbp) >= 1

    def test_inr_native_price_rejected(self):
        inr = currency_for_country("IN")
        with pytest.raises(ValueError, match="native price"):
            convert_usd_cents(500, inr)


# ── price formatting ──────────────────────────────────────────────────────────

class TestFormatPrice:
    def test_whole_amount_no_decimal(self):
        usd = currency_info("usd")
        assert format_price(500, usd) == "$5"

    def test_fractional_amount_two_decimals(self):
        usd = currency_info("usd")
        assert format_price(525, usd) == "$5.25"

    def test_inr_uses_rupee_symbol(self):
        inr = currency_info("inr")
        assert format_price(41500, inr) == "₹415"


# ── legacy region shim ────────────────────────────────────────────────────────

class TestLegacyRegion:
    @pytest.mark.parametrize("legacy,expected", [
        ("in", "IN"), ("IN", "IN"), ("global", "US"), ("us", "US"),
        ("usd", "US"), (None, None), ("", None), ("xx", None),
    ])
    def test_shim_translates_back_compat_param(self, legacy, expected):
        assert country_from_legacy_region(legacy) == expected


# ── geo: header-based detection ───────────────────────────────────────────────

def _mock_request(headers: dict[str, str] | None = None, client_host: str | None = None):
    req = MagicMock()
    req.headers = headers or {}
    if client_host:
        req.client = MagicMock()
        req.client.host = client_host
    else:
        req.client = None
    return req


class TestHeaderDetection:
    def test_cloudflare_header_trusted(self):
        req = _mock_request({"cf-ipcountry": "DE"})
        assert _country_from_headers(req) == "DE"

    def test_vercel_header_trusted(self):
        req = _mock_request({"x-vercel-ip-country": "FR"})
        assert _country_from_headers(req) == "FR"

    def test_cloudflare_xx_unknown_ignored(self):
        # CF uses XX for Tor / anonymous proxy / unknown
        req = _mock_request({"cf-ipcountry": "XX"})
        assert _country_from_headers(req) is None

    def test_lowercase_header_value_normalised(self):
        req = _mock_request({"cf-ipcountry": "us"})
        assert _country_from_headers(req) == "US"

    def test_missing_header_returns_none(self):
        req = _mock_request({})
        assert _country_from_headers(req) is None

    def test_garbage_value_rejected(self):
        req = _mock_request({"cf-ipcountry": "12"})
        assert _country_from_headers(req) is None


# ── geo: client IP extraction ─────────────────────────────────────────────────

class TestClientIP:
    def test_public_ip_from_xff(self):
        req = _mock_request({"x-forwarded-for": "8.8.8.8"})
        assert _client_ip(req) == "8.8.8.8"

    def test_first_public_ip_picked_from_xff_chain(self):
        # XFF chain: client, then proxies
        req = _mock_request({"x-forwarded-for": "10.0.0.1, 8.8.8.8, 1.1.1.1"})
        # Skips the private 10.0.0.1, takes the first public address
        assert _client_ip(req) == "8.8.8.8"

    def test_private_ip_rejected(self):
        req = _mock_request({"x-forwarded-for": "10.0.0.1"})
        assert _client_ip(req) is None

    def test_loopback_rejected(self):
        req = _mock_request({"x-forwarded-for": "127.0.0.1"})
        assert _client_ip(req) is None

    def test_falls_back_to_request_client_host(self):
        req = _mock_request({}, client_host="8.8.4.4")
        assert _client_ip(req) == "8.8.4.4"

    def test_garbage_ip_skipped(self):
        req = _mock_request({"x-forwarded-for": "not-an-ip, 8.8.8.8"})
        assert _client_ip(req) == "8.8.8.8"


# ── geo cache ─────────────────────────────────────────────────────────────────

class TestGeoCache:
    def setup_method(self):
        _cache.clear()

    def test_miss_returns_sentinel(self):
        result = _cache_get("8.8.8.8")
        assert result is ...

    def test_set_then_get(self):
        _cache_set("8.8.8.8", "US")
        assert _cache_get("8.8.8.8") == "US"

    def test_negative_lookup_cached(self):
        # None means "looked up but unknown" — different from "no entry"
        _cache_set("8.8.8.8", None)
        assert _cache_get("8.8.8.8") is None
        assert _cache_get("1.1.1.1") is ...

    def test_expired_entry_evicted(self):
        _cache["8.8.8.8"] = ("US", time.monotonic() - 1)  # already expired
        assert _cache_get("8.8.8.8") is ...
        assert "8.8.8.8" not in _cache
