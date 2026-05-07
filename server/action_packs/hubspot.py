"""HubSpot CRM action pack."""
from __future__ import annotations

import httpx

from server.action_packs import ActionPackContext, ActionPackTool

PACK_ID = "hubspot"
PACK_NAME = "HubSpot CRM"
PACK_DESCRIPTION = "Manage CRM contacts and deals — look up customers, create/update contacts, log notes, and track deals."
INTEGRATION_ID = "hubspot"
ICON = "hubspot"

_TIMEOUT = 10.0
_BASE = "https://api.hubapi.com"


def _headers(cfg: dict) -> dict:
    return {"Authorization": f"Bearer {cfg['api_key']}", "Content-Type": "application/json"}


async def _lookup_contact_by_email(args: dict, ctx: ActionPackContext) -> dict:
    cfg = ctx.config
    email = args["email"]
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            resp = await c.post(
                f"{_BASE}/crm/v3/objects/contacts/search",
                json={
                    "filterGroups": [{"filters": [
                        {"propertyName": "email", "operator": "EQ", "value": email}
                    ]}],
                    "limit": 1,
                    "properties": ["email", "firstname", "lastname", "phone", "company", "lifecyclestage", "hs_object_id"],
                },
                headers=_headers(cfg),
            )
        if resp.status_code != 200:
            return {"success": False, "error": f"HubSpot {resp.status_code}: {resp.text[:200]}"}
        results = resp.json().get("results", [])
        if not results:
            return {"success": True, "found": False, "message": f"No contact found for {email}"}
        p = results[0].get("properties", {})
        return {
            "success": True, "found": True,
            "contact": {
                "id": results[0]["id"],
                "email": p.get("email"), "firstname": p.get("firstname"),
                "lastname": p.get("lastname"), "company": p.get("company"),
                "phone": p.get("phone"), "lifecyclestage": p.get("lifecyclestage"),
            },
        }
    except httpx.TimeoutException:
        return {"success": False, "error": "HubSpot request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


async def _create_or_update_contact(args: dict, ctx: ActionPackContext) -> dict:
    cfg = ctx.config
    email = args["email"]
    props = {k: v for k, v in args.items() if v is not None and v != ""}
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            # Try create first; 409 = already exists → update
            resp = await c.post(
                f"{_BASE}/crm/v3/objects/contacts",
                json={"properties": props},
                headers=_headers(cfg),
            )
            if resp.status_code == 409:
                # Find existing contact
                search = await c.post(
                    f"{_BASE}/crm/v3/objects/contacts/search",
                    json={"filterGroups": [{"filters": [{"propertyName": "email", "operator": "EQ", "value": email}]}], "limit": 1},
                    headers=_headers(cfg),
                )
                if search.status_code == 200 and search.json().get("results"):
                    contact_id = search.json()["results"][0]["id"]
                    patch = await c.patch(
                        f"{_BASE}/crm/v3/objects/contacts/{contact_id}",
                        json={"properties": props},
                        headers=_headers(cfg),
                    )
                    if patch.status_code == 200:
                        return {"success": True, "contact_id": contact_id, "message": "Contact updated.", "action": "updated"}
                return {"success": False, "error": "Contact already exists but could not be updated."}
            if resp.status_code not in (200, 201):
                return {"success": False, "error": f"HubSpot {resp.status_code}: {resp.text[:200]}"}
        contact_id = resp.json().get("id")
        return {"success": True, "contact_id": contact_id, "message": "Contact created.", "action": "created"}
    except httpx.TimeoutException:
        return {"success": False, "error": "HubSpot request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


async def _log_note(args: dict, ctx: ActionPackContext) -> dict:
    cfg = ctx.config
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            payload: dict = {
                "properties": {
                    "hs_note_body": args["note"],
                    "hs_timestamp": str(int(__import__("time").time() * 1000)),
                }
            }
            resp = await c.post(f"{_BASE}/crm/v3/objects/notes", json=payload, headers=_headers(cfg))
            if resp.status_code not in (200, 201):
                return {"success": False, "error": f"HubSpot {resp.status_code}: {resp.text[:200]}"}
            note_id = resp.json().get("id")
            # Associate with contact if contact_id provided
            if args.get("contact_id") and note_id:
                await c.put(
                    f"{_BASE}/crm/v3/objects/notes/{note_id}/associations/contacts/{args['contact_id']}/note_to_contact",
                    headers=_headers(cfg),
                )
        return {"success": True, "note_id": note_id, "message": "Note logged in HubSpot."}
    except httpx.TimeoutException:
        return {"success": False, "error": "HubSpot request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


async def _create_deal(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.hubspot import create_deal
    return await create_deal(ctx.config, args)


async def _get_deals_for_contact(args: dict, ctx: ActionPackContext) -> dict:
    cfg = ctx.config
    contact_id = args.get("contact_id")
    email = args.get("email")
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            if not contact_id and email:
                search = await c.post(
                    f"{_BASE}/crm/v3/objects/contacts/search",
                    json={"filterGroups": [{"filters": [{"propertyName": "email", "operator": "EQ", "value": email}]}], "limit": 1},
                    headers=_headers(cfg),
                )
                if search.status_code == 200 and search.json().get("results"):
                    contact_id = search.json()["results"][0]["id"]
            if not contact_id:
                return {"success": False, "error": "Provide either contact_id or email."}
            resp = await c.get(
                f"{_BASE}/crm/v3/objects/contacts/{contact_id}/associations/deals",
                headers=_headers(cfg),
            )
            if resp.status_code != 200:
                return {"success": False, "error": f"HubSpot {resp.status_code}: {resp.text[:200]}"}
            deal_ids = [r["id"] for r in resp.json().get("results", [])]
            deals = []
            for did in deal_ids[:5]:
                dr = await c.get(
                    f"{_BASE}/crm/v3/objects/deals/{did}",
                    params={"properties": "dealname,amount,dealstage,closedate"},
                    headers=_headers(cfg),
                )
                if dr.status_code == 200:
                    p = dr.json().get("properties", {})
                    deals.append({"id": did, "name": p.get("dealname"), "amount": p.get("amount"), "stage": p.get("dealstage")})
        return {"success": True, "deals": deals, "count": len(deals)}
    except httpx.TimeoutException:
        return {"success": False, "error": "HubSpot request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


async def _update_deal_stage(args: dict, ctx: ActionPackContext) -> dict:
    cfg = ctx.config
    deal_id = args["deal_id"]
    stage = args["stage"]
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            resp = await c.patch(
                f"{_BASE}/crm/v3/objects/deals/{deal_id}",
                json={"properties": {"dealstage": stage}},
                headers=_headers(cfg),
            )
        if resp.status_code != 200:
            return {"success": False, "error": f"HubSpot {resp.status_code}: {resp.text[:200]}"}
        return {"success": True, "message": f"Deal {deal_id} stage updated to '{stage}'."}
    except httpx.TimeoutException:
        return {"success": False, "error": "HubSpot request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


ACTIONS: list[ActionPackTool] = [
    ActionPackTool(
        name="lookup_contact_by_email",
        description="Find a HubSpot CRM contact by their email address.",
        input_schema={
            "type": "object",
            "properties": {"email": {"type": "string"}},
            "required": ["email"],
        },
        handler=_lookup_contact_by_email,
        category="lookup",
    ),
    ActionPackTool(
        name="create_or_update_contact",
        description="Create a new HubSpot contact or update an existing one by email.",
        input_schema={
            "type": "object",
            "properties": {
                "email": {"type": "string"},
                "firstname": {"type": "string"},
                "lastname": {"type": "string"},
                "phone": {"type": "string"},
                "company": {"type": "string"},
                "lifecyclestage": {"type": "string", "enum": ["lead", "subscriber", "customer", "opportunity"]},
            },
            "required": ["email"],
        },
        handler=_create_or_update_contact,
        category="create",
    ),
    ActionPackTool(
        name="log_note",
        description="Log an interaction note on a HubSpot contact.",
        input_schema={
            "type": "object",
            "properties": {
                "note": {"type": "string"},
                "contact_id": {"type": "string", "description": "HubSpot contact ID (optional)"},
            },
            "required": ["note"],
        },
        handler=_log_note,
        category="create",
    ),
    ActionPackTool(
        name="create_deal",
        description="Create a new deal in HubSpot CRM.",
        input_schema={
            "type": "object",
            "properties": {
                "dealname": {"type": "string"},
                "amount": {"type": "number"},
                "pipeline": {"type": "string", "default": "default"},
                "dealstage": {"type": "string", "default": "appointmentscheduled"},
                "contact_email": {"type": "string"},
            },
            "required": ["dealname"],
        },
        handler=_create_deal,
        category="create",
    ),
    ActionPackTool(
        name="get_deals_for_contact",
        description="Get deals associated with a HubSpot contact.",
        input_schema={
            "type": "object",
            "properties": {
                "email": {"type": "string"},
                "contact_id": {"type": "string"},
            },
        },
        handler=_get_deals_for_contact,
        category="lookup",
    ),
    ActionPackTool(
        name="update_deal_stage",
        description="Move a HubSpot deal to a different pipeline stage.",
        input_schema={
            "type": "object",
            "properties": {
                "deal_id": {"type": "string"},
                "stage": {"type": "string", "description": "HubSpot deal stage ID"},
            },
            "required": ["deal_id", "stage"],
        },
        handler=_update_deal_stage,
        category="update",
    ),
]
