"""Freshdesk Support action pack."""
from __future__ import annotations

import httpx

from server.action_packs import ActionPackContext, ActionPackTool

PACK_ID = "freshdesk"
PACK_NAME = "Freshdesk Support"
PACK_DESCRIPTION = "Manage Freshdesk tickets — look up customer history, create and update tickets, add notes, and resolve issues."
INTEGRATION_ID = "freshdesk"
ICON = "freshdesk"

_TIMEOUT = 10.0
_STATUS = {2: "Open", 3: "Pending", 4: "Resolved", 5: "Closed"}
_PRIORITY = {1: "Low", 2: "Medium", 3: "High", 4: "Urgent"}
_STATUS_REV = {"open": 2, "pending": 3, "resolved": 4, "closed": 5}
_PRIORITY_REV = {"low": 1, "medium": 2, "high": 3, "urgent": 4}


def _auth(cfg: dict) -> tuple[str, str]:
    return (cfg["api_key"], "X")


def _base(cfg: dict) -> str:
    domain = cfg["domain"].rstrip("/")
    if not domain.startswith("http"):
        domain = f"https://{domain}"
    return f"{domain}/api/v2"


async def _lookup_customer_tickets(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.freshdesk import list_tickets
    return await list_tickets(ctx.config, args)


async def _get_ticket(args: dict, ctx: ActionPackContext) -> dict:
    cfg = ctx.config
    ticket_id = args["ticket_id"]
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            resp = await c.get(f"{_base(cfg)}/tickets/{ticket_id}", auth=_auth(cfg))
        if resp.status_code != 200:
            return {"success": False, "error": f"Freshdesk {resp.status_code}: {resp.text[:200]}"}
        t = resp.json()
        return {
            "success": True,
            "ticket": {
                "id": t.get("id"), "subject": t.get("subject"),
                "description_text": t.get("description_text"),
                "status": _STATUS.get(t.get("status"), t.get("status")),
                "priority": _PRIORITY.get(t.get("priority"), t.get("priority")),
                "requester_id": t.get("requester_id"),
                "created_at": t.get("created_at"),
            },
        }
    except httpx.TimeoutException:
        return {"success": False, "error": "Freshdesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


async def _create_ticket(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.freshdesk import create_ticket
    return await create_ticket(ctx.config, args)


async def _add_private_note(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.freshdesk import add_note
    return await add_note(ctx.config, {**args, "private": True})


async def _send_reply(args: dict, ctx: ActionPackContext) -> dict:
    cfg = ctx.config
    ticket_id = args["ticket_id"]
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            resp = await c.post(
                f"{_base(cfg)}/tickets/{ticket_id}/reply",
                json={"body": args["message"]},
                auth=_auth(cfg),
            )
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"Freshdesk {resp.status_code}: {resp.text[:200]}"}
        return {"success": True, "message": f"Reply sent on ticket #{ticket_id}."}
    except httpx.TimeoutException:
        return {"success": False, "error": "Freshdesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


async def _change_status(args: dict, ctx: ActionPackContext) -> dict:
    cfg = ctx.config
    ticket_id = args["ticket_id"]
    status_int = _STATUS_REV.get(args["status"].lower(), 2)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            resp = await c.put(
                f"{_base(cfg)}/tickets/{ticket_id}",
                json={"status": status_int},
                auth=_auth(cfg),
            )
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"Freshdesk {resp.status_code}: {resp.text[:200]}"}
        return {"success": True, "message": f"Ticket #{ticket_id} status set to '{args['status']}'."}
    except httpx.TimeoutException:
        return {"success": False, "error": "Freshdesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


async def _resolve_ticket(args: dict, ctx: ActionPackContext) -> dict:
    cfg = ctx.config
    ticket_id = args["ticket_id"]
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            resp = await c.put(
                f"{_base(cfg)}/tickets/{ticket_id}",
                json={"status": 4},  # Resolved
                auth=_auth(cfg),
            )
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"Freshdesk {resp.status_code}: {resp.text[:200]}"}
        return {"success": True, "message": f"Ticket #{ticket_id} marked as resolved."}
    except httpx.TimeoutException:
        return {"success": False, "error": "Freshdesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


ACTIONS: list[ActionPackTool] = [
    ActionPackTool(
        name="lookup_customer_tickets",
        description="List recent Freshdesk tickets for a customer email address.",
        input_schema={
            "type": "object",
            "properties": {
                "email": {"type": "string", "description": "Customer email"},
                "limit": {"type": "integer", "default": 5},
            },
            "required": ["email"],
        },
        handler=_lookup_customer_tickets,
        category="lookup",
    ),
    ActionPackTool(
        name="get_ticket",
        description="Get full details of a Freshdesk ticket by its ID.",
        input_schema={
            "type": "object",
            "properties": {
                "ticket_id": {"type": "integer"},
            },
            "required": ["ticket_id"],
        },
        handler=_get_ticket,
        category="lookup",
    ),
    ActionPackTool(
        name="create_ticket",
        description="Create a new Freshdesk support ticket.",
        input_schema={
            "type": "object",
            "properties": {
                "subject": {"type": "string"},
                "description": {"type": "string"},
                "email": {"type": "string", "description": "Requester email"},
                "priority": {"type": "integer", "enum": [1, 2, 3, 4], "default": 1, "description": "1=Low,2=Medium,3=High,4=Urgent"},
            },
            "required": ["subject", "description", "email"],
        },
        handler=_create_ticket,
        category="create",
    ),
    ActionPackTool(
        name="add_private_note",
        description="Add a private internal note to a Freshdesk ticket (not visible to customer).",
        input_schema={
            "type": "object",
            "properties": {
                "ticket_id": {"type": "integer"},
                "body": {"type": "string"},
            },
            "required": ["ticket_id", "body"],
        },
        handler=_add_private_note,
        category="update",
    ),
    ActionPackTool(
        name="send_reply",
        description="Send a public reply to the customer on a Freshdesk ticket.",
        input_schema={
            "type": "object",
            "properties": {
                "ticket_id": {"type": "integer"},
                "message": {"type": "string"},
            },
            "required": ["ticket_id", "message"],
        },
        handler=_send_reply,
        category="update",
    ),
    ActionPackTool(
        name="change_ticket_status",
        description="Change the status of a Freshdesk ticket.",
        input_schema={
            "type": "object",
            "properties": {
                "ticket_id": {"type": "integer"},
                "status": {"type": "string", "enum": ["open", "pending", "resolved", "closed"]},
            },
            "required": ["ticket_id", "status"],
        },
        handler=_change_status,
        category="update",
    ),
    ActionPackTool(
        name="resolve_ticket",
        description="Mark a Freshdesk ticket as resolved.",
        input_schema={
            "type": "object",
            "properties": {
                "ticket_id": {"type": "integer"},
            },
            "required": ["ticket_id"],
        },
        handler=_resolve_ticket,
        category="update",
    ),
]
