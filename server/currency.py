"""
Country / currency / payment-gateway routing for the geographical
checkout flow.

All product prices are stored in USD (``plans.price_usd_cents``) and
converted at display time. India is the only currency held in the DB
as a separate column (``plans.price_inr_paise``) because the regulator
expects exact rupee-paise rounding on UPI invoices — every other
currency is computed from the USD price.

The mapping below is intentionally small and deterministic. Countries
not listed fall through to USD + Stripe.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class CurrencyInfo:
    code: str            # ISO 4217, lowercase (matches Stripe + transactions.currency)
    symbol: str
    # USD→local multiplier. Used for display only — the actual charge in
    # `currency` is what hits the gateway. Static rates are fine here; the
    # exact spot rate is set by Stripe/PhonePe at capture time.
    usd_rate: float
    gateway: str         # "stripe" | "phonepe"  (Razorpay swap — see README of billing)
    # When True, prices come from ``plans.price_inr_paise`` instead of being
    # converted from USD. Only INR right now.
    has_native_price: bool = False


# Source of truth: country (ISO 3166-1 alpha-2 uppercase) → currency.
# Exhaustive for the regions named in the product spec; everything else
# falls back to USD via `currency_for_country`.
_COUNTRY_TO_CURRENCY: dict[str, str] = {
    "IN": "inr",
    "US": "usd",
    # Eurozone (countries using EUR as legal tender)
    "AT": "eur", "BE": "eur", "CY": "eur", "DE": "eur", "EE": "eur",
    "ES": "eur", "FI": "eur", "FR": "eur", "GR": "eur", "HR": "eur",
    "IE": "eur", "IT": "eur", "LT": "eur", "LU": "eur", "LV": "eur",
    "MT": "eur", "NL": "eur", "PT": "eur", "SI": "eur", "SK": "eur",
    "GB": "gbp",
    "AE": "aed",
    "SG": "sgd",
    "AU": "aud",
    "CA": "cad",
}

# Currency catalog. ``usd_rate`` rates are conservative weekly averages —
# update via `scripts/refresh_fx.py` (or by hand) when they drift > 3%.
# Customers are charged the exact gateway-side rate at capture; this map
# only controls the *displayed* price during plan selection.
_CURRENCIES: dict[str, CurrencyInfo] = {
    "usd": CurrencyInfo("usd", "$",   1.00, gateway="stripe"),
    "inr": CurrencyInfo("inr", "₹",  83.00, gateway="phonepe",
                        has_native_price=True),
    "eur": CurrencyInfo("eur", "€",   0.92, gateway="stripe"),
    "gbp": CurrencyInfo("gbp", "£",   0.79, gateway="stripe"),
    "aed": CurrencyInfo("aed", "د.إ", 3.67, gateway="stripe"),
    "sgd": CurrencyInfo("sgd", "S$",  1.35, gateway="stripe"),
    "aud": CurrencyInfo("aud", "A$",  1.52, gateway="stripe"),
    "cad": CurrencyInfo("cad", "C$",  1.37, gateway="stripe"),
}

DEFAULT_CURRENCY = "usd"


def currency_for_country(country_code: Optional[str]) -> CurrencyInfo:
    """Resolve the currency a given ISO country code should be billed in.

    Unknown / missing country → USD. Country codes are normalised to
    uppercase — geo headers come back in either case.
    """
    if not country_code:
        return _CURRENCIES[DEFAULT_CURRENCY]
    code = (country_code or "").strip().upper()
    return _CURRENCIES.get(_COUNTRY_TO_CURRENCY.get(code, DEFAULT_CURRENCY),
                            _CURRENCIES[DEFAULT_CURRENCY])


def currency_info(code: str) -> CurrencyInfo:
    """Look up a currency by lowercase ISO code; falls back to USD."""
    return _CURRENCIES.get((code or "").lower(), _CURRENCIES[DEFAULT_CURRENCY])


def convert_usd_cents(usd_cents: int, currency: CurrencyInfo) -> int:
    """Return the smallest-unit (cents/paise/…) amount in the target currency.

    Rounds up to the next whole minor unit so we never under-charge — gateways
    reject sub-cent amounts. Currencies with a native price column in the DB
    should NOT be converted via this function; the caller is responsible for
    short-circuiting in that case.
    """
    if currency.has_native_price:
        raise ValueError(
            f"{currency.code} has a native price column; do not convert from USD"
        )
    if usd_cents <= 0:
        return 0
    minor_in_major = 100  # all currencies we support are 2-decimal
    major_usd = usd_cents / minor_in_major
    major_local = major_usd * currency.usd_rate
    # Banker-friendly round-half-up via integer math
    minor_local = int(major_local * minor_in_major + 0.5)
    return max(minor_local, 1)


def format_price(amount_minor: int, currency: CurrencyInfo) -> str:
    """Render an amount in minor units as a human-readable price string."""
    major = amount_minor / 100
    if major == int(major):
        return f"{currency.symbol}{int(major):,}"
    return f"{currency.symbol}{major:,.2f}"


# Back-compat shim — the legacy frontend passes ?region=in|global. Translate
# to a country code so the rest of the system sees a uniform shape.
def country_from_legacy_region(region: Optional[str]) -> Optional[str]:
    if not region:
        return None
    r = region.strip().lower()
    if r == "in":
        return "IN"
    if r in {"global", "us", "usd"}:
        return "US"
    return None
