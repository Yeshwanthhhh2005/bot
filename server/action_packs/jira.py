"""Jira action pack."""
from __future__ import annotations

import httpx

from server.action_packs import ActionPackContext, ActionPackTool

PACK_ID = "jira"
PACK_NAME = "Jira"
PACK_DESCRIPTION = "Manage Jira issues — search, create bugs and tasks, add comments, transition issues, and log time."
INTEGRATION_ID = "jira"
ICON = "jira"

_TIMEOUT = 10.0


async def _search_issues(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.jira import search_issues
    return await search_issues(ctx.config, args)


async def _get_issue(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.jira import _headers, _base
    cfg = ctx.config
    key = args["issue_key"]
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            resp = await c.get(
                f"{_base(cfg)}/rest/api/3/issue/{key}",
                params={"fields": "summary,status,priority,assignee,description,created,updated,labels,issuetype"},
                headers=_headers(cfg),
            )
        if resp.status_code != 200:
            return {"success": False, "error": f"Jira {resp.status_code}: {resp.text[:200]}"}
        f = resp.json().get("fields", {})
        return {
            "success": True,
            "issue": {
                "key": key,
                "summary": f.get("summary"),
                "status": (f.get("status") or {}).get("name"),
                "priority": (f.get("priority") or {}).get("name"),
                "assignee": ((f.get("assignee") or {}).get("displayName")),
                "issue_type": (f.get("issuetype") or {}).get("name"),
                "labels": f.get("labels", []),
                "created": f.get("created"),
            },
        }
    except httpx.TimeoutException:
        return {"success": False, "error": "Jira request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


async def _create_bug(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.jira import create_issue
    return await create_issue(ctx.config, {**args, "issue_type": "Bug"})


async def _create_task(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.jira import create_issue
    return await create_issue(ctx.config, {**args, "issue_type": "Task"})


async def _add_comment(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.jira import add_comment
    return await add_comment(ctx.config, args)


async def _transition_issue(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.jira import _headers, _base
    cfg = ctx.config
    key = args["issue_key"]
    target_status = args["status"].lower()
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            tr = await c.get(f"{_base(cfg)}/rest/api/3/issue/{key}/transitions", headers=_headers(cfg))
            if tr.status_code != 200:
                return {"success": False, "error": f"Could not fetch transitions: {tr.status_code}"}
            transitions = tr.json().get("transitions", [])
            match = next((t for t in transitions if target_status in t["name"].lower()), None)
            if not match:
                names = [t["name"] for t in transitions]
                return {"success": False, "error": f"No transition matching '{target_status}'. Available: {names}"}
            resp = await c.post(
                f"{_base(cfg)}/rest/api/3/issue/{key}/transitions",
                json={"transition": {"id": match["id"]}},
                headers=_headers(cfg),
            )
        if resp.status_code not in (200, 204):
            return {"success": False, "error": f"Jira {resp.status_code}: {resp.text[:200]}"}
        return {"success": True, "message": f"Issue {key} transitioned to '{match['name']}'."}
    except httpx.TimeoutException:
        return {"success": False, "error": "Jira request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


async def _assign_issue(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.jira import _headers, _base
    cfg = ctx.config
    key = args["issue_key"]
    assignee_email = args.get("assignee_email")
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            # Resolve account id from email
            account_id = None
            if assignee_email:
                user_resp = await c.get(
                    f"{_base(cfg)}/rest/api/3/user/search",
                    params={"query": assignee_email},
                    headers=_headers(cfg),
                )
                if user_resp.status_code == 200 and user_resp.json():
                    account_id = user_resp.json()[0].get("accountId")
            resp = await c.put(
                f"{_base(cfg)}/rest/api/3/issue/{key}/assignee",
                json={"accountId": account_id},
                headers=_headers(cfg),
            )
        if resp.status_code not in (200, 204):
            return {"success": False, "error": f"Jira {resp.status_code}: {resp.text[:200]}"}
        return {"success": True, "message": f"Issue {key} assigned to {assignee_email or 'unassigned'}."}
    except httpx.TimeoutException:
        return {"success": False, "error": "Jira request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


ACTIONS: list[ActionPackTool] = [
    ActionPackTool(
        name="search_issues",
        description="Search Jira issues by text or JQL query.",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Text to search"},
                "jql": {"type": "string", "description": "Raw JQL (overrides query)"},
                "status": {"type": "string"},
                "limit": {"type": "integer", "default": 5},
            },
        },
        handler=_search_issues,
        category="lookup",
    ),
    ActionPackTool(
        name="get_issue",
        description="Get full details of a Jira issue by its key (e.g. PROJ-123).",
        input_schema={
            "type": "object",
            "properties": {"issue_key": {"type": "string"}},
            "required": ["issue_key"],
        },
        handler=_get_issue,
        category="lookup",
    ),
    ActionPackTool(
        name="create_bug",
        description="Create a Bug issue in Jira.",
        input_schema={
            "type": "object",
            "properties": {
                "summary": {"type": "string"},
                "description": {"type": "string"},
                "priority": {"type": "string", "enum": ["Low", "Medium", "High", "Critical"], "default": "Medium"},
                "labels": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["summary"],
        },
        handler=_create_bug,
        category="create",
    ),
    ActionPackTool(
        name="create_task",
        description="Create a Task issue in Jira.",
        input_schema={
            "type": "object",
            "properties": {
                "summary": {"type": "string"},
                "description": {"type": "string"},
                "priority": {"type": "string", "default": "Medium"},
                "labels": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["summary"],
        },
        handler=_create_task,
        category="create",
    ),
    ActionPackTool(
        name="add_comment",
        description="Add a comment to a Jira issue.",
        input_schema={
            "type": "object",
            "properties": {
                "issue_key": {"type": "string"},
                "comment": {"type": "string"},
            },
            "required": ["issue_key", "comment"],
        },
        handler=_add_comment,
        category="update",
    ),
    ActionPackTool(
        name="transition_issue",
        description="Move a Jira issue to a different status (e.g. 'In Progress', 'Done').",
        input_schema={
            "type": "object",
            "properties": {
                "issue_key": {"type": "string"},
                "status": {"type": "string", "description": "Target status name"},
            },
            "required": ["issue_key", "status"],
        },
        handler=_transition_issue,
        category="update",
    ),
    ActionPackTool(
        name="assign_issue",
        description="Assign a Jira issue to a team member by email.",
        input_schema={
            "type": "object",
            "properties": {
                "issue_key": {"type": "string"},
                "assignee_email": {"type": "string"},
            },
            "required": ["issue_key"],
        },
        handler=_assign_issue,
        category="update",
    ),
]
