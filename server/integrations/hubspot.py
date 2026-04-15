"""
HubSpot CRM API v3 executor.

Handles contact creation, deal creation, and contact search.
Auth: Bearer token (HubSpot Private App Token).
"""
from __future__ import annotations

import httpx

_TIMEOUT = 10.0
_BASE = "https://api.hubapi.com"


def _headers(config: dict) -> dict:
    return {
        "Authorization": f"Bearer {config['api_key']}",
        "Content-Type": "application/json",
    }


async def create_contact(config: dict, params: dict) -> dict:
    """
    Create a contact in HubSpot CRM.

    Config keys: api_key
    Params keys: email (req), firstname, lastname, phone, company, jobtitle, lifecyclestage
    """
    props = {k: v for k, v in params.items() if v is not None and v != ""}
    props.setdefault("lifecyclestage", "lead")

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                f"{_BASE}/crm/v3/objects/contacts",
                json={"properties": props},
                headers=_headers(config),
            )
        if resp.status_code == 409:
            return {"success": True, "contact_id": None, "message": "Contact already exists in HubSpot."}
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"HubSpot error ({resp.status_code}): {resp.text[:200]}"}
        contact_id = resp.json().get("id")
        return {"success": True, "contact_id": contact_id, "message": "Contact created in HubSpot."}
    except httpx.TimeoutException:
        return {"success": False, "error": "HubSpot request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"HubSpot request failed: {exc}"}


async def create_deal(config: dict, params: dict) -> dict:
    """
    Create a deal in HubSpot CRM.

    Params keys: dealname (req), amount, pipeline, dealstage, contact_email
    """
    props: dict = {
        "dealname": params["dealname"],
        "pipeline": params.get("pipeline", "default"),
        "dealstage": params.get("dealstage", "appointmentscheduled"),
    }
    if params.get("amount") is not None:
        props["amount"] = str(params["amount"])

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                f"{_BASE}/crm/v3/objects/deals",
                json={"properties": props},
                headers=_headers(config),
            )
            if resp.status_code not in (200, 201):
                return {"success": False, "error": f"HubSpot error ({resp.status_code}): {resp.text[:200]}"}
            deal_id = resp.json().get("id")

            # Associate with contact by email if provided
            if params.get("contact_email") and deal_id:
                search = await client.post(
                    f"{_BASE}/crm/v3/objects/contacts/search",
                    json={
                        "filterGroups": [{"filters": [{"propertyName": "email", "operator": "EQ", "value": params["contact_email"]}]}],
                        "limit": 1,
                        "properties": ["email"],
                    },
                    headers=_headers(config),
                )
                if search.status_code == 200:
                    results = search.json().get("results", [])
                    if results:
                        contact_id = results[0]["id"]
                        await client.put(
                            f"{_BASE}/crm/v3/objects/deals/{deal_id}/associations/contacts/{contact_id}/deal_to_contact",
                            headers=_headers(config),
                        )

        return {
            "success": True,
            "deal_id": deal_id,
            "message": f"Deal '{params['dealname']}' created in HubSpot.",
        }
    except httpx.TimeoutException:
        return {"success": False, "error": "HubSpot request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"HubSpot request failed: {exc}"}


async def search_contacts(config: dict, params: dict) -> dict:
    """
    Search HubSpot contacts by query string.

    Params keys: query (req), limit (default 5, max 10)
    """
    limit = min(int(params.get("limit", 5)), 10)

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                f"{_BASE}/crm/v3/objects/contacts/search",
                json={
                    "query": params["query"],
                    "limit": limit,
                    "properties": ["email", "firstname", "lastname", "phone", "company"],
                },
                headers=_headers(config),
            )
        if resp.status_code != 200:
            return {"success": False, "error": f"HubSpot error ({resp.status_code}): {resp.text[:200]}"}
        results = resp.json().get("results", [])
        contacts = []
        for r in results:
            p = r.get("properties", {})
            name_parts = [p.get("firstname") or "", p.get("lastname") or ""]
            contacts.append({
                "email": p.get("email"),
                "name": " ".join(x for x in name_parts if x).strip() or None,
                "company": p.get("company"),
                "phone": p.get("phone"),
            })
        return {"success": True, "contacts": contacts, "count": len(contacts)}
    except httpx.TimeoutException:
        return {"success": False, "error": "HubSpot request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"HubSpot request failed: {exc}"}
