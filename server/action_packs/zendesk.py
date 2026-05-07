"""Zendesk Support action pack."""
from __future__ import annotations

import httpx

from server.action_packs import ActionPackContext, ActionPackTool

PACK_ID = "zendesk"
PACK_NAME = "Zendesk Support"
PACK_DESCRIPTION = "Handle support tickets — look up customers, create and update tickets, add notes, process refund requests."
INTEGRATION_ID = "zendesk"
ICON = "zendesk"

_TIMEOUT = 10.0


def _auth(cfg: dict) -> tuple[str, str]:
    return (f"{cfg['email']}/token", cfg["api_token"])


def _base(cfg: dict) -> str:
    return f"https://{cfg['subdomain']}.zendesk.com/api/v2"


async def _lookup_customer_by_email(args: dict, ctx: ActionPackContext) -> dict:
    cfg = ctx.config
    limit = min(int(args.get("limit", 5)), 10)
    email = args["email"]
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            resp = await c.get(
                f"{_base(cfg)}/search.json",
                params={"query": f"type:ticket requester:{email}"},
                auth=_auth(cfg),
            )
        if resp.status_code != 200:
            return {"success": False, "error": f"Zendesk {resp.status_code}: {resp.text[:200]}"}
        results = resp.json().get("results", [])[:limit]
        tickets = [
            {"id": t["id"], "subject": t.get("subject"), "status": t.get("status"),
             "priority": t.get("priority"), "created_at": t.get("created_at")}
            for t in results
        ]
        return {"success": True, "email": email, "tickets": tickets, "count": len(tickets)}
    except httpx.TimeoutException:
        return {"success": False, "error": "Zendesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


async def _get_ticket(args: dict, ctx: ActionPackContext) -> dict:
    cfg = ctx.config
    ticket_id = args["ticket_id"]
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            resp = await c.get(f"{_base(cfg)}/tickets/{ticket_id}.json", auth=_auth(cfg))
        if resp.status_code != 200:
            return {"success": False, "error": f"Zendesk {resp.status_code}: {resp.text[:200]}"}
        t = resp.json().get("ticket", {})
        return {
            "success": True,
            "ticket": {
                "id": t.get("id"), "subject": t.get("subject"),
                "description": t.get("description"), "status": t.get("status"),
                "priority": t.get("priority"), "requester_id": t.get("requester_id"),
                "created_at": t.get("created_at"), "updated_at": t.get("updated_at"),
            },
        }
    except httpx.TimeoutException:
        return {"success": False, "error": "Zendesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


async def _create_ticket(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.zendesk import create_ticket
    return await create_ticket(ctx.config, args)


async def _add_internal_note(args: dict, ctx: ActionPackContext) -> dict:
    cfg = ctx.config
    ticket_id = args["ticket_id"]
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            resp = await c.put(
                f"{_base(cfg)}/tickets/{ticket_id}.json",
                json={"ticket": {"comment": {"body": args["note"], "public": False}}},
                auth=_auth(cfg),
            )
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"Zendesk {resp.status_code}: {resp.text[:200]}"}
        return {"success": True, "message": f"Internal note added to ticket #{ticket_id}."}
    except httpx.TimeoutException:
        return {"success": False, "error": "Zendesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


async def _add_public_reply(args: dict, ctx: ActionPackContext) -> dict:
    cfg = ctx.config
    ticket_id = args["ticket_id"]
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            resp = await c.put(
                f"{_base(cfg)}/tickets/{ticket_id}.json",
                json={"ticket": {"comment": {"body": args["message"], "public": True}}},
                auth=_auth(cfg),
            )
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"Zendesk {resp.status_code}: {resp.text[:200]}"}
        return {"success": True, "message": f"Public reply sent on ticket #{ticket_id}."}
    except httpx.TimeoutException:
        return {"success": False, "error": "Zendesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


async def _change_ticket_status(args: dict, ctx: ActionPackContext) -> dict:
    cfg = ctx.config
    ticket_id = args["ticket_id"]
    status = args["status"]
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            resp = await c.put(
                f"{_base(cfg)}/tickets/{ticket_id}.json",
                json={"ticket": {"status": status}},
                auth=_auth(cfg),
            )
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"Zendesk {resp.status_code}: {resp.text[:200]}"}
        return {"success": True, "message": f"Ticket #{ticket_id} status changed to '{status}'."}
    except httpx.TimeoutException:
        return {"success": False, "error": "Zendesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


async def _escalate_to_tier2(args: dict, ctx: ActionPackContext) -> dict:
    cfg = ctx.config
    ticket_id = args["ticket_id"]
    reason = args.get("reason", "Customer request")
    note = f"[ESCALATED TO TIER 2] Reason: {reason}"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            resp = await c.put(
                f"{_base(cfg)}/tickets/{ticket_id}.json",
                json={"ticket": {
                    "priority": "high",
                    "tags": ["escalated", "tier2"],
                    "comment": {"body": note, "public": False},
                }},
                auth=_auth(cfg),
            )
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"Zendesk {resp.status_code}: {resp.text[:200]}"}
        return {"success": True, "message": f"Ticket #{ticket_id} escalated to Tier 2. Priority set to high."}
    except httpx.TimeoutException:
        return {"success": False, "error": "Zendesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


async def _issue_refund(args: dict, ctx: ActionPackContext) -> dict:
    """Creates a high-priority refund ticket tagged for payment team processing."""
    customer_email = args["customer_email"]
    order_id = args.get("order_id", "N/A")
    amount = args.get("amount", "N/A")
    reason = args["reason"]
    subject = f"[REFUND REQUEST] Order {order_id} — {customer_email}"
    description = (
        f"Refund requested for customer {customer_email}.\n"
        f"Order ID: {order_id}\n"
        f"Amount: {amount}\n"
        f"Reason: {reason}"
    )
    from server.integrations.zendesk import create_ticket
    return await create_ticket(ctx.config, {
        "subject": subject,
        "description": description,
        "requester_email": customer_email,
        "priority": "urgent",
        "tags": ["refund", "payment-team"],
    })


ACTIONS: list[ActionPackTool] = [
    ActionPackTool(
        name="lookup_customer_by_email",
        description="Find all Zendesk tickets submitted by a customer's email address.",
        input_schema={
            "type": "object",
            "properties": {
                "email": {"type": "string", "description": "Customer email address"},
                "limit": {"type": "integer", "default": 5, "description": "Max tickets to return"},
            },
            "required": ["email"],
        },
        handler=_lookup_customer_by_email,
        category="lookup",
    ),
    ActionPackTool(
        name="get_ticket",
        description="Get full details of a Zendesk ticket by its numeric ID.",
        input_schema={
            "type": "object",
            "properties": {
                "ticket_id": {"type": "integer", "description": "Zendesk ticket ID"},
            },
            "required": ["ticket_id"],
        },
        handler=_get_ticket,
        category="lookup",
    ),
    ActionPackTool(
        name="create_ticket",
        description="Create a new Zendesk support ticket on behalf of a customer.",
        input_schema={
            "type": "object",
            "properties": {
                "subject": {"type": "string"},
                "description": {"type": "string"},
                "requester_email": {"type": "string"},
                "priority": {"type": "string", "enum": ["low", "normal", "high", "urgent"], "default": "normal"},
            },
            "required": ["subject", "description"],
        },
        handler=_create_ticket,
        category="create",
    ),
    ActionPackTool(
        name="add_internal_note",
        description="Add a private internal note to a Zendesk ticket (not visible to the customer).",
        input_schema={
            "type": "object",
            "properties": {
                "ticket_id": {"type": "integer"},
                "note": {"type": "string", "description": "Note text"},
            },
            "required": ["ticket_id", "note"],
        },
        handler=_add_internal_note,
        category="update",
    ),
    ActionPackTool(
        name="add_public_reply",
        description="Send a public reply to the customer on a Zendesk ticket.",
        input_schema={
            "type": "object",
            "properties": {
                "ticket_id": {"type": "integer"},
                "message": {"type": "string", "description": "Reply message text"},
            },
            "required": ["ticket_id", "message"],
        },
        handler=_add_public_reply,
        category="update",
    ),
    ActionPackTool(
        name="change_ticket_status",
        description="Change the status of a Zendesk ticket (open, pending, solved, closed).",
        input_schema={
            "type": "object",
            "properties": {
                "ticket_id": {"type": "integer"},
                "status": {"type": "string", "enum": ["open", "pending", "solved", "closed"]},
            },
            "required": ["ticket_id", "status"],
        },
        handler=_change_ticket_status,
        category="update",
    ),
    ActionPackTool(
        name="escalate_to_tier2",
        description="Escalate a support ticket to Tier 2 — sets priority to high, adds escalation note, and tags the ticket.",
        input_schema={
            "type": "object",
            "properties": {
                "ticket_id": {"type": "integer"},
                "reason": {"type": "string", "description": "Reason for escalation"},
            },
            "required": ["ticket_id"],
        },
        handler=_escalate_to_tier2,
        category="update",
    ),
    ActionPackTool(
        name="issue_refund",
        description="Initiate a refund request by creating an urgent refund ticket tagged for payment team processing.",
        input_schema={
            "type": "object",
            "properties": {
                "customer_email": {"type": "string"},
                "order_id": {"type": "string", "description": "Order or transaction ID"},
                "amount": {"type": "string", "description": "Refund amount (e.g. '$29.99')"},
                "reason": {"type": "string"},
            },
            "required": ["customer_email", "reason"],
        },
        handler=_issue_refund,
        requires_confirmation=True,
        category="destructive",
    ),
]
