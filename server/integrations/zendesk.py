"""
Zendesk REST API v2 executor.

Handles ticket creation, updates, and full-text search via the Zendesk REST API.
Auth: Basic auth — username is "{email}/token", password is the API token.
"""
from __future__ import annotations

import httpx

_TIMEOUT = 10.0


def _auth(config: dict) -> tuple[str, str]:
    return (f"{config['email']}/token", config["api_token"])


def _base(config: dict) -> str:
    return f"https://{config['subdomain']}.zendesk.com/api/v2"


async def create_ticket(config: dict, params: dict) -> dict:
    """
    Create a Zendesk support ticket.

    Config keys: subdomain, email, api_token
    Params keys: subject (req), description (req), priority, requester_email, tags
    """
    ticket: dict = {
        "subject": params["subject"],
        "comment": {"body": params["description"]},
        "priority": params.get("priority", "normal"),
    }
    if params.get("requester_email"):
        ticket["requester"] = {"email": params["requester_email"]}
    if params.get("tags"):
        ticket["tags"] = params["tags"]

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                f"{_base(config)}/tickets.json",
                json={"ticket": ticket},
                auth=_auth(config),
            )
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"Zendesk error ({resp.status_code}): {resp.text[:200]}"}
        ticket_id = resp.json()["ticket"]["id"]
        return {"success": True, "ticket_id": ticket_id, "message": f"Ticket #{ticket_id} created successfully."}
    except httpx.TimeoutException:
        return {"success": False, "error": "Zendesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Zendesk request failed: {exc}"}


async def update_ticket(config: dict, params: dict) -> dict:
    """
    Update an existing Zendesk ticket.

    Params keys: ticket_id (req), status, comment, priority, tags
    """
    ticket_id = params["ticket_id"]
    ticket: dict = {}
    if params.get("status"):
        ticket["status"] = params["status"]
    if params.get("priority"):
        ticket["priority"] = params["priority"]
    if params.get("tags"):
        ticket["tags"] = params["tags"]
    if params.get("comment"):
        ticket["comment"] = {"body": params["comment"]}

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.put(
                f"{_base(config)}/tickets/{ticket_id}.json",
                json={"ticket": ticket},
                auth=_auth(config),
            )
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"Zendesk error ({resp.status_code}): {resp.text[:200]}"}
        return {"success": True, "ticket_id": ticket_id, "message": f"Ticket #{ticket_id} updated."}
    except httpx.TimeoutException:
        return {"success": False, "error": "Zendesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Zendesk request failed: {exc}"}


async def search_tickets(config: dict, params: dict) -> dict:
    """
    Search Zendesk tickets by query string.

    Params keys: query (req), limit (default 5, max 10)
    """
    limit = min(int(params.get("limit", 5)), 10)
    query = f"type:ticket {params['query']}"

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(
                f"{_base(config)}/search.json",
                params={"query": query},
                auth=_auth(config),
            )
        if resp.status_code != 200:
            return {"success": False, "error": f"Zendesk error ({resp.status_code}): {resp.text[:200]}"}
        results = resp.json().get("results", [])[:limit]
        tickets = [
            {
                "id": t["id"],
                "subject": t.get("subject"),
                "status": t.get("status"),
                "priority": t.get("priority"),
            }
            for t in results
        ]
        return {"success": True, "tickets": tickets, "count": len(tickets)}
    except httpx.TimeoutException:
        return {"success": False, "error": "Zendesk request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Zendesk request failed: {exc}"}
