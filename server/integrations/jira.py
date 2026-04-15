"""
Jira Cloud REST API v3 executor.

Handles issue creation, JQL search, and comment posting.
Auth: HTTP Basic — Base64("{email}:{api_token}").
Descriptions use Atlassian Document Format (ADF), not plain text.
"""
from __future__ import annotations

import base64

import httpx

_TIMEOUT = 10.0


def _headers(config: dict) -> dict:
    token = base64.b64encode(
        f"{config['email']}:{config['api_token']}".encode()
    ).decode()
    return {"Authorization": f"Basic {token}", "Content-Type": "application/json"}


def _base(config: dict) -> str:
    return f"https://{config['domain'].rstrip('/')}"


def _adf(text: str) -> dict:
    """Wrap plain text in Atlassian Document Format."""
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {
                "type": "paragraph",
                "content": [{"type": "text", "text": text}],
            }
        ],
    }


async def create_issue(config: dict, params: dict) -> dict:
    """
    Create a Jira issue.

    Config keys: domain, email, api_token, project_key
    Params keys: summary (req), description, issue_type, priority, labels, assignee_email
    """
    fields: dict = {
        "project": {"key": config["project_key"]},
        "summary": params["summary"],
        "issuetype": {"name": params.get("issue_type", "Task")},
        "priority": {"name": params.get("priority", "Medium")},
    }
    if params.get("description"):
        fields["description"] = _adf(params["description"])
    if params.get("labels"):
        fields["labels"] = params["labels"]

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                f"{_base(config)}/rest/api/3/issue",
                json={"fields": fields},
                headers=_headers(config),
            )
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"Jira error ({resp.status_code}): {resp.text[:200]}"}
        key = resp.json().get("key")
        domain = config["domain"].rstrip("/")
        return {
            "success": True,
            "issue_key": key,
            "issue_url": f"https://{domain}/browse/{key}",
            "message": f"Issue {key} created.",
        }
    except httpx.TimeoutException:
        return {"success": False, "error": "Jira request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Jira request failed: {exc}"}


async def search_issues(config: dict, params: dict) -> dict:
    """
    Search Jira issues using JQL.

    Params keys: query (text search), jql (raw JQL, takes precedence), status, limit (default 5, max 10)
    """
    limit = min(int(params.get("limit", 5)), 10)

    if params.get("jql"):
        jql = params["jql"]
    elif params.get("query"):
        jql = f'text ~ "{params["query"]}"'
        if params.get("status"):
            jql += f' AND status = "{params["status"]}"'
    elif params.get("status"):
        jql = f'status = "{params["status"]}" ORDER BY created DESC'
    else:
        jql = "ORDER BY created DESC"

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                f"{_base(config)}/rest/api/3/search",
                json={
                    "jql": jql,
                    "maxResults": limit,
                    "fields": ["summary", "status", "priority", "assignee", "created"],
                },
                headers=_headers(config),
            )
        if resp.status_code != 200:
            return {"success": False, "error": f"Jira error ({resp.status_code}): {resp.text[:200]}"}
        issues_raw = resp.json().get("issues", [])
        issues = [
            {
                "key": i["key"],
                "summary": i["fields"].get("summary"),
                "status": (i["fields"].get("status") or {}).get("name"),
                "priority": (i["fields"].get("priority") or {}).get("name"),
            }
            for i in issues_raw
        ]
        return {"success": True, "issues": issues, "count": len(issues)}
    except httpx.TimeoutException:
        return {"success": False, "error": "Jira request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Jira request failed: {exc}"}


async def add_comment(config: dict, params: dict) -> dict:
    """
    Add a comment to a Jira issue.

    Params keys: issue_key (req), comment (req)
    """
    issue_key = params["issue_key"]

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                f"{_base(config)}/rest/api/3/issue/{issue_key}/comment",
                json={"body": _adf(params["comment"])},
                headers=_headers(config),
            )
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"Jira error ({resp.status_code}): {resp.text[:200]}"}
        return {"success": True, "message": f"Comment added to {issue_key}."}
    except httpx.TimeoutException:
        return {"success": False, "error": "Jira request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Jira request failed: {exc}"}
