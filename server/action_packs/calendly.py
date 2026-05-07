"""Calendly action pack."""
from __future__ import annotations

from server.action_packs import ActionPackContext, ActionPackTool

PACK_ID = "calendly"
PACK_NAME = "Calendly"
PACK_DESCRIPTION = "Schedule meetings — share booking links, check upcoming meetings, and list available event types."
INTEGRATION_ID = "calendly"
ICON = "calendly"


async def _get_booking_link(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.calendly import share_booking_link
    return await share_booking_link(ctx.config, args)


async def _list_upcoming_meetings(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.calendly import list_upcoming_events
    return await list_upcoming_events(ctx.config, args)


async def _list_event_types(args: dict, ctx: ActionPackContext) -> dict:
    import httpx
    from server.integrations.calendly import _get_user_uri, _headers, _BASE
    cfg = ctx.config
    try:
        async with httpx.AsyncClient(timeout=10.0) as c:
            user_uri = await _get_user_uri(c, cfg)
            if not user_uri:
                return {"success": False, "error": "Could not fetch Calendly user info."}
            resp = await c.get(
                f"{_BASE}/event_types",
                params={"user": user_uri, "active": "true"},
                headers=_headers(cfg),
            )
        if resp.status_code != 200:
            return {"success": False, "error": f"Calendly {resp.status_code}: {resp.text[:200]}"}
        types = [
            {"name": et.get("name"), "duration": et.get("duration"), "url": et.get("scheduling_url")}
            for et in resp.json().get("collection", [])
        ]
        return {"success": True, "event_types": types, "count": len(types)}
    except Exception as exc:
        return {"success": False, "error": str(exc)}


ACTIONS: list[ActionPackTool] = [
    ActionPackTool(
        name="get_booking_link",
        description="Get a Calendly booking link to share with a customer for scheduling.",
        input_schema={
            "type": "object",
            "properties": {
                "meeting_type": {"type": "string", "description": "Type of meeting (optional)"},
            },
        },
        handler=_get_booking_link,
        category="lookup",
    ),
    ActionPackTool(
        name="list_upcoming_meetings",
        description="List upcoming scheduled Calendly meetings.",
        input_schema={
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 5},
            },
        },
        handler=_list_upcoming_meetings,
        category="lookup",
    ),
    ActionPackTool(
        name="list_event_types",
        description="List all active Calendly event types with their booking URLs.",
        input_schema={"type": "object", "properties": {}},
        handler=_list_event_types,
        category="lookup",
    ),
]
