#!/usr/bin/env python3
"""
Post-deploy smoke test — runs against a live URL after deploy and fails CI
if any critical surface is broken.

Covers the surfaces a deploy can break in non-obvious ways:
  1. /health        — basic liveness
  2. /ready         — DB pool + JWKS reachable
  3. /api/embed/config — production embed snippet generator works
  4. /widget.v1.js  — widget script serves + has CORP header set
  5. /api/billing/region — geo + currency mapping intact
  6. /api/billing/plans  — DB-backed catalog loads + USD prices render
  7. CORS preflight on /api/widget/query — cross-origin embed works

Usage:
  python scripts/smoke_test.py https://api-staging.botgpt.ai
  python scripts/smoke_test.py https://api.botgpt.ai

Exit code 0 = all checks pass. Non-zero = something is broken; abort the
deploy / shift traffic back.
"""
from __future__ import annotations

import sys
from typing import Callable

import httpx


_TIMEOUT = httpx.Timeout(15.0, connect=10.0)
_FAILS: list[str] = []


def _check(name: str, fn: Callable[[httpx.Client], None]) -> None:
    """Run *fn* and record failure if it raises."""
    print(f"  → {name} ... ", end="", flush=True)
    try:
        with httpx.Client(timeout=_TIMEOUT, follow_redirects=False) as client:
            fn(client)
        print("OK")
    except Exception as exc:
        print(f"FAIL ({exc})")
        _FAILS.append(f"{name}: {exc}")


def check_health(base: str) -> None:
    def fn(c):
        r = c.get(f"{base}/health")
        assert r.status_code == 200, f"status={r.status_code}"
        body = r.json()
        assert body.get("status") in ("ok", "healthy"), f"body={body!r}"
    _check("GET /health", fn)


def check_ready(base: str) -> None:
    def fn(c):
        r = c.get(f"{base}/ready")
        assert r.status_code == 200, (
            f"status={r.status_code} body={r.text[:200]!r} — "
            f"likely DB pool or JWKS unreachable"
        )
    _check("GET /ready", fn)


def check_embed_config(base: str) -> None:
    def fn(c):
        r = c.get(f"{base}/api/embed/config")
        assert r.status_code == 200, f"status={r.status_code}"
        data = r.json()
        for key in ("api_base", "widget_base", "widget_script_url"):
            assert data.get(key), f"missing key {key!r} in response: {data!r}"
        # Production URLs must be HTTPS — catches accidental PUBLIC_BASE_URL=http://...
        assert data["api_base"].startswith("https://"), (
            f"api_base is not HTTPS: {data['api_base']!r}. "
            "Check PUBLIC_BASE_URL env var."
        )
    _check("GET /api/embed/config", fn)


def check_widget_script(base: str) -> None:
    def fn(c):
        r = c.get(f"{base}/widget.v1.js", headers={"Origin": "https://customer.example.com"})
        assert r.status_code == 200, f"status={r.status_code}"
        corp = r.headers.get("cross-origin-resource-policy")
        assert corp == "cross-origin", (
            f"Cross-Origin-Resource-Policy header is {corp!r} — "
            "must be 'cross-origin' or Chrome's CORB blocks the script on embed sites."
        )
        # Sanity: the file actually contains widget code.
        assert "botgpt" in r.text.lower() or "widget" in r.text.lower(), (
            "widget.v1.js body doesn't look like widget code"
        )
    _check("GET /widget.v1.js (CORP + body)", fn)


def check_billing_region(base: str) -> None:
    def fn(c):
        # Mock a Cloudflare header — production-realistic path that doesn't
        # require an ipapi.co network round-trip.
        r = c.get(f"{base}/api/billing/region", headers={"cf-ipcountry": "IN"})
        assert r.status_code == 200, f"status={r.status_code}"
        body = r.json()
        assert body.get("country") == "IN", f"country={body.get('country')!r}"
        assert body.get("currency") == "inr", f"currency={body.get('currency')!r}"
    _check("GET /api/billing/region (cf-ipcountry=IN)", fn)


def check_billing_plans(base: str) -> None:
    def fn(c):
        r = c.get(f"{base}/api/billing/plans?country=US")
        assert r.status_code == 200, f"status={r.status_code}"
        body = r.json()
        assert body.get("currency") == "usd", f"currency={body.get('currency')!r}"
        plans = body.get("plans", [])
        assert plans, "no plans returned — DB might be empty"
        # At least one paid plan should exist.
        paid = [p for p in plans if p.get("price", 0) > 0]
        assert paid, f"no paid plans returned (got {len(plans)} total)"
    _check("GET /api/billing/plans (DB-backed catalog)", fn)


def check_widget_cors_preflight(base: str) -> None:
    def fn(c):
        # Simulate an embedding browser preflight from a customer domain.
        r = c.options(
            f"{base}/api/widget/query",
            headers={
                "Origin": "https://shop.customer.example.com",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type",
            },
        )
        assert r.status_code in (200, 204), f"status={r.status_code}"
        ao = r.headers.get("access-control-allow-origin", "")
        # The middleware must echo the customer origin (not '*' — credentials
        # mode requires the literal origin).
        assert ao == "https://shop.customer.example.com", (
            f"Access-Control-Allow-Origin={ao!r} — "
            "widget endpoint should echo the requesting origin for any-domain embed."
        )
    _check("OPTIONS /api/widget/query (cross-origin preflight)", fn)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("Usage: smoke_test.py <base-url>", file=sys.stderr)
        print("       (e.g. https://api-staging.botgpt.ai)", file=sys.stderr)
        return 2

    base = argv[1].rstrip("/")
    print(f"Smoke testing {base}")
    print()

    check_health(base)
    check_ready(base)
    check_embed_config(base)
    check_widget_script(base)
    check_billing_region(base)
    check_billing_plans(base)
    check_widget_cors_preflight(base)

    print()
    if _FAILS:
        print(f"✗ {len(_FAILS)} check(s) FAILED:")
        for f in _FAILS:
            print(f"  - {f}")
        return 1
    print("✓ All smoke checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
