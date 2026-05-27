"""
Public configuration the dashboard uses to render the embed snippet.

The embed snippet generator (client/src/pages/dashboard/embed.tsx) needs to
know where the widget script is hosted *in production* — which may be a
different domain than the API (typical GCP split: api.botgpt.com + Cloud
Run for the API, widget.botgpt.com + Cloud Storage + CDN for the script).

This endpoint returns the URL the dashboard should bake into the snippet.
Kept separate from /api/billing/region so it has no dependency on auth or
geolocation and stays cacheable at the CDN.
"""
from __future__ import annotations

from fastapi import APIRouter, Request

from server.config import get_settings

router = APIRouter(prefix="/api/embed", tags=["embed"])


def _strip(url: str) -> str:
    return (url or "").rstrip("/")


@router.get("/config")
async def get_embed_config(request: Request) -> dict:
    """Return URLs the embed snippet should use.

    - ``api_base``    — where the widget's runtime requests go
                        (POST /api/widget/query, /api/widget/handoff, …).
    - ``widget_base`` — where the ``widget.v1.js`` file is hosted. Falls
                        back to ``api_base`` when ``WIDGET_BASE_URL`` is
                        unset, which is the right default for a single-
                        domain deploy.

    Both fields are absolute URLs WITHOUT a trailing slash so the dashboard
    can string-concat ``${widget_base}/widget.v1.js`` cleanly.
    """
    s = get_settings()
    # Prefer explicit settings; fall back to the request's own scheme+host
    # so a single-domain dev or staging deploy still gets sensible defaults.
    api_base = _strip(s.public_base_url) or _strip(str(request.base_url))
    widget_base = _strip(s.widget_base_url) or api_base
    return {
        "api_base": api_base,
        "widget_base": widget_base,
        "widget_script_url": f"{widget_base}/widget.v1.js",
    }
