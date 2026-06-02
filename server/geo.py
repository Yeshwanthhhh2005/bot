"""
IP → country resolution for the geographical currency detection flow.

Resolution order (cheapest first):
  1. CDN-supplied country header (``CF-IPCountry`` / ``X-Vercel-IP-Country`` /
     ``X-Country-Code``) — zero network cost, accurate, set by the edge.
  2. In-memory TTL cache keyed by IP — 24h, bounded at 10k entries.
  3. ``ipapi.co/{ip}/country/`` text endpoint — free tier, 1k req/day.
     Returns the ISO alpha-2 code as plain text.
  4. None — caller decides the fallback (typically USD + Stripe).

All resolution is wrapped in a ~1.5s budget; the chat / checkout flows
must never block on geo lookups.
"""
from __future__ import annotations

import ipaddress
import logging
import time
from typing import Optional

import httpx
from fastapi import Request

logger = logging.getLogger(__name__)

_CACHE_TTL_SEC = 24 * 3600
_CACHE_MAX_ENTRIES = 10_000
_LOOKUP_TIMEOUT_SEC = 1.5

# {ip: (country_or_None, expires_at_monotonic)}
_cache: dict[str, tuple[Optional[str], float]] = {}


def _client_ip(request: Request) -> Optional[str]:
    """Best-effort client IP. Honors the standard proxy headers but rejects
    obviously-private addresses so a misconfigured proxy can't poison the
    geo cache with `10.0.0.1`.
    """
    fwd = request.headers.get("x-forwarded-for") or ""
    candidates: list[str] = []
    if fwd:
        candidates.extend(part.strip() for part in fwd.split(",") if part.strip())
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        candidates.append(real_ip.strip())
    if request.client and request.client.host:
        candidates.append(request.client.host)

    for raw in candidates:
        try:
            parsed = ipaddress.ip_address(raw)
        except ValueError:
            continue
        if parsed.is_private or parsed.is_loopback or parsed.is_link_local:
            continue
        return str(parsed)
    return None


def _country_from_headers(request: Request) -> Optional[str]:
    """Trust the CDN/edge if it set a country header — no network round-trip."""
    for header in ("cf-ipcountry", "x-vercel-ip-country", "x-country-code"):
        val = request.headers.get(header)
        if not val:
            continue
        code = val.strip().upper()
        # Cloudflare uses 'XX' for unknown / Tor / anonymous proxy
        if len(code) == 2 and code.isalpha() and code != "XX":
            return code
    return None


def _cache_get(ip: str) -> Optional[Optional[str]]:
    """Returns the cached country (or None for "looked up but unknown"),
    or the sentinel `...` when there's no cached entry.
    """
    entry = _cache.get(ip)
    if not entry:
        return ...  # type: ignore[return-value]
    country, expires = entry
    if time.monotonic() > expires:
        _cache.pop(ip, None)
        return ...  # type: ignore[return-value]
    return country


def _cache_set(ip: str, country: Optional[str]) -> None:
    if len(_cache) >= _CACHE_MAX_ENTRIES:
        # Cheap eviction: drop the oldest 10% rather than a full LRU.
        # Bounded staleness (24h) limits the impact of imperfect eviction.
        to_drop = sorted(_cache.items(), key=lambda kv: kv[1][1])[: _CACHE_MAX_ENTRIES // 10]
        for k, _ in to_drop:
            _cache.pop(k, None)
    _cache[ip] = (country, time.monotonic() + _CACHE_TTL_SEC)


async def _lookup_via_ipapi(ip: str) -> Optional[str]:
    """ipapi.co text endpoint. Returns the ISO alpha-2 code or None."""
    url = f"https://ipapi.co/{ip}/country/"
    try:
        async with httpx.AsyncClient(timeout=_LOOKUP_TIMEOUT_SEC) as client:
            resp = await client.get(url, headers={"User-Agent": "BotPlexus/1.0"})
    except Exception as exc:
        logger.info("geo: ipapi.co lookup failed for %s: %s", ip, exc)
        return None
    if resp.status_code != 200:
        logger.info("geo: ipapi.co returned %s for %s", resp.status_code, ip)
        return None
    body = (resp.text or "").strip().upper()
    if len(body) == 2 and body.isalpha():
        return body
    logger.info("geo: ipapi.co returned non-code body for %s: %r", ip, body[:32])
    return None


async def resolve_country(request: Request) -> Optional[str]:
    """Return the ISO alpha-2 country code for the request's origin IP.

    Best-effort — returns None when the IP can't be resolved (local dev,
    private network, geo API rate-limited, etc.). Callers should fall back
    to USD + Stripe in that case.
    """
    header_country = _country_from_headers(request)
    if header_country:
        return header_country

    ip = _client_ip(request)
    if not ip:
        return None

    cached = _cache_get(ip)
    if cached is not ...:
        return cached  # type: ignore[return-value]

    country = await _lookup_via_ipapi(ip)
    _cache_set(ip, country)
    return country
