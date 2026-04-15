"""
Calendly API v2 executor.

Handles booking link sharing and upcoming event listing.
Auth: Bearer token (Personal Access Token).
"""
from __future__ import annotations

import httpx

_TIMEOUT = 10.0
_BASE = "https://api.calendly.com"


def _headers(config: dict) -> dict:
    return {"Authorization": f"Bearer {config['personal_token']}"}


async def _get_user_uri(client: httpx.AsyncClient, config: dict) -> str | None:
    """Fetch the authenticated user's URI (needed for other API calls)."""
    resp = await client.get(f"{_BASE}/users/me", headers=_headers(config))
    if resp.status_code != 200:
        return None
    return resp.json().get("resource", {}).get("uri")


async def share_booking_link(config: dict, params: dict) -> dict:
    """
    Retrieve and share a Calendly booking link.

    Config keys: personal_token, booking_url (optional static URL)
    Params keys: meeting_type (optional)
    """
    booking_url = (config.get("booking_url") or "").strip()
    meeting_type = (params.get("meeting_type") or "").strip()

    # Use static URL if configured — no API call needed
    if booking_url:
        msg = (
            f"You can schedule a {meeting_type} here: {booking_url}"
            if meeting_type
            else f"Book a time here: {booking_url}"
        )
        return {"success": True, "booking_url": booking_url, "message": msg}

    # Fetch event types from API
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            user_uri = await _get_user_uri(client, config)
            if not user_uri:
                return {"success": False, "error": "Could not fetch Calendly user info — check your Personal Access Token"}

            resp = await client.get(
                f"{_BASE}/event_types",
                params={"user": user_uri, "active": "true"},
                headers=_headers(config),
            )
            if resp.status_code != 200:
                return {"success": False, "error": f"Calendly error ({resp.status_code}): {resp.text[:200]}"}

            event_types = resp.json().get("collection", [])
            if not event_types:
                return {"success": False, "error": "No active event types found in Calendly"}

            # Fuzzy match on meeting_type name, fall back to first result
            selected = event_types[0]
            if meeting_type:
                mt_lower = meeting_type.lower()
                for et in event_types:
                    if mt_lower in (et.get("name") or "").lower():
                        selected = et
                        break

            url = selected.get("scheduling_url", "")
            msg = (
                f"You can book a {meeting_type} here: {url}"
                if meeting_type
                else f"Book a time here: {url}"
            )
            return {"success": True, "booking_url": url, "message": msg}
    except httpx.TimeoutException:
        return {"success": False, "error": "Calendly request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Calendly request failed: {exc}"}


async def list_upcoming_events(config: dict, params: dict) -> dict:
    """
    List upcoming scheduled Calendly events.

    Params keys: limit (default 5, max 10), email (optional, filter by invitee)
    """
    limit = min(int(params.get("limit", 5)), 10)

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            user_uri = await _get_user_uri(client, config)
            if not user_uri:
                return {"success": False, "error": "Could not fetch Calendly user info — check your Personal Access Token"}

            resp = await client.get(
                f"{_BASE}/scheduled_events",
                params={
                    "user": user_uri,
                    "status": "active",
                    "count": limit,
                    "sort": "start_time:asc",
                },
                headers=_headers(config),
            )
            if resp.status_code != 200:
                return {"success": False, "error": f"Calendly error ({resp.status_code}): {resp.text[:200]}"}

            events = resp.json().get("collection", [])
            result = [
                {
                    "name": e.get("name"),
                    "start_time": e.get("start_time"),
                    "invitee_count": (e.get("invitees_counter") or {}).get("active", 0),
                }
                for e in events
            ]
            return {"success": True, "events": result, "count": len(result)}
    except httpx.TimeoutException:
        return {"success": False, "error": "Calendly request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Calendly request failed: {exc}"}
