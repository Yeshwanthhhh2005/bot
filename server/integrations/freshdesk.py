"""
Freshdesk REST API v2 executor.

Handles ticket creation, listing, and private note addition.
Auth: HTTP Basic — api_key as username, "X" as password.
"""
from __future__ import annotations

import httpx

_TIMEOUT = 10.0

_STATUS_LABEL = {2: "Open", 3: "Pending", 4: "Resolved", 5: "Closed"}
_PRIORITY_LABEL = {1: "Low", 2: "Medium", 3: "High", 4: "Urgent"}


def _auth(config: dict) -> tuple[str, str]:
    return (config["api_key"], "X")


def _base(config: dict) -> str:
    domain = config["domain"].rstrip("/")
    if not domain.startswith("http"):
        domain = f"https://{domain}"
    return f"{domain}/api/v2"


async def create_ticket(config: dict, params: dict) -> dict:
    """
    Create a Freshdesk support ticket.

    Config keys: domain, api_key
    Params keys: subject (req), description (req), email (req), priority, status, type, tags
    """
    payload: dict = {
        "subject": params["subject"],
        "description": params["description"],
        "email": params["email"],
        "priority": params.get("priority", 1),
        "status": params.get("status", 2),
    }
    if params.get("type"):
        payload["type"] = params["type"]
    if params.get("tags"):
        payload["tags"] = params["tags"]

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                f"{_base(config)}/tickets",
                json=payload,
                auth=_auth(config),
            )
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"Freshdesk error ({resp.status_code}): {resp.text[:200]}"}
        ticket_id = resp.json().get("id")
        return {"success": True, "ticket_id": ticket_id, "message": f"Freshdesk ticket #{ticket_id} created."}
    except httpx.TimeoutException:
        return {"success": False, "error": "Freshdesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Freshdesk request failed: {exc}"}


async def list_tickets(config: dict, params: dict) -> dict:
    """
    List recent Freshdesk tickets, optionally filtered by requester email or status.

    Params keys: email, status, limit (default 5, max 10)
    """
    limit = min(int(params.get("limit", 5)), 10)
    query_params: dict = {
        "per_page": limit,
        "order_by": "created_at",
        "order_type": "desc",
    }
    if params.get("email"):
        query_params["email"] = params["email"]
    if params.get("status") is not None:
        query_params["status"] = params["status"]

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(
                f"{_base(config)}/tickets",
                params=query_params,
                auth=_auth(config),
            )
        if resp.status_code != 200:
            return {"success": False, "error": f"Freshdesk error ({resp.status_code}): {resp.text[:200]}"}
        raw = resp.json()
        tickets = [
            {
                "id": t["id"],
                "subject": t.get("subject"),
                "status": _STATUS_LABEL.get(t.get("status"), t.get("status")),
                "priority": _PRIORITY_LABEL.get(t.get("priority"), t.get("priority")),
            }
            for t in raw
        ]
        return {"success": True, "tickets": tickets, "count": len(tickets)}
    except httpx.TimeoutException:
        return {"success": False, "error": "Freshdesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Freshdesk request failed: {exc}"}


async def add_note(config: dict, params: dict) -> dict:
    """
    Add a private note to a Freshdesk ticket.

    Params keys: ticket_id (req), body (req), private (default True)
    """
    ticket_id = params["ticket_id"]

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                f"{_base(config)}/tickets/{ticket_id}/notes",
                json={
                    "body": params["body"],
                    "private": params.get("private", True),
                },
                auth=_auth(config),
            )
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"Freshdesk error ({resp.status_code}): {resp.text[:200]}"}
        return {"success": True, "message": f"Note added to ticket #{ticket_id}."}
    except httpx.TimeoutException:
        return {"success": False, "error": "Freshdesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Freshdesk request failed: {exc}"}
