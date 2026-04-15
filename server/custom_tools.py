"""
Dynamic tool registration and execution for user-defined custom actions.

get_tools_for_project() merges built-in tools with all active custom_actions
for a project, returning an OpenAI-compatible tool list ready for the chat
completions API.

execute_custom_action() dispatches the call to either a webhook or a
pre-built integration executor.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any
from uuid import UUID

import httpx

logger = logging.getLogger(__name__)

# Plan limits: max custom actions per plan
_PLAN_ACTION_LIMITS: dict[str, int] = {
    "free":       0,
    "starter":    0,
    "growth":     3,
    "pro":        5,
    "business":   20,
    "scale":      9999,
    "enterprise": 9999,
}


# ── Tool list ─────────────────────────────────────────────────────────────────

async def get_tools_for_project(pool, project_id: UUID) -> list[dict]:
    """
    Return OpenAI-format tool list: built-in tools + all active custom actions.
    Custom action function names are prefixed with 'custom_' to avoid conflicts.
    """
    from server.function_tools import BUILT_IN_TOOLS

    tools = list(BUILT_IN_TOOLS)

    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT id, name, description, parameters_schema
                   FROM custom_actions
                   WHERE project_id = $1 AND active = TRUE
                   ORDER BY created_at ASC""",
                project_id,
            )

        for row in rows:
            schema = row["parameters_schema"]
            if isinstance(schema, str):
                try:
                    schema = json.loads(schema)
                except Exception:
                    schema = {"type": "object", "properties": {}}

            tools.append({
                "type": "function",
                "function": {
                    "name": f"custom_{row['id'].hex[:12]}",
                    "description": row["description"],
                    "parameters": schema or {"type": "object", "properties": {}},
                },
            })
    except Exception:
        logger.exception("get_tools_for_project: failed for project %s", project_id)

    return tools


# ── Dispatch ──────────────────────────────────────────────────────────────────

async def execute_custom_action(
    pool,
    project_id: UUID,
    action_name: str,
    arguments: dict,
) -> dict[str, Any]:
    """
    Execute a custom action identified by its generated name (custom_XXXXXXXXXXXX).
    Returns a result dict sent back to OpenAI as the tool result.
    """
    id_prefix = action_name.removeprefix("custom_")

    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """SELECT * FROM custom_actions
                   WHERE project_id = $1
                     AND starts_with(id::text, $2)
                     AND active = TRUE""",
                project_id, id_prefix,
            )
    except Exception:
        # starts_with may not be available on older Postgres; fall back to LIKE
        try:
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    """SELECT * FROM custom_actions
                       WHERE project_id = $1
                         AND id::text LIKE $2
                         AND active = TRUE""",
                    project_id, f"{id_prefix}%",
                )
        except Exception:
            logger.exception("execute_custom_action: DB lookup failed for %s", action_name)
            return {"success": False, "error": "Action lookup failed"}

    if not row:
        logger.warning("execute_custom_action: not found — %s project=%s", action_name, project_id)
        return {"success": False, "error": "Action not found"}

    t0 = time.monotonic()
    try:
        if row["action_type"] == "webhook":
            result = await _execute_webhook(pool, row, arguments)
        elif row["action_type"] == "integration":
            result = await _execute_integration(pool, row, arguments)
        else:
            result = {"success": False, "error": f"Unknown action type: {row['action_type']}"}
    except Exception:
        logger.exception("execute_custom_action: unhandled error action=%s", row["id"])
        result = {"success": False, "error": row["error_message"] or "Action failed unexpectedly"}

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    logger.info(
        "execute_custom_action: action=%s type=%s elapsed_ms=%d success=%s",
        row["id"], row["action_type"], elapsed_ms, result.get("success"),
    )

    # Fire-and-forget stats update
    import asyncio
    asyncio.create_task(_update_stats(pool, row["id"]))

    return result


async def _update_stats(pool, action_id: UUID):
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """UPDATE custom_actions
                   SET execution_count = execution_count + 1, last_executed_at = now()
                   WHERE id = $1""",
                action_id,
            )
    except Exception:
        logger.exception("_update_stats: failed for action %s", action_id)


# ── Webhook executor ──────────────────────────────────────────────────────────

async def _execute_webhook(pool, row, arguments: dict) -> dict:
    url = (row["webhook_url"] or "").strip()
    if not url:
        return {"success": False, "error": "Webhook URL is not configured"}

    method = (row["webhook_method"] or "POST").upper()
    raw_headers = row["webhook_headers"]
    headers: dict = json.loads(raw_headers) if isinstance(raw_headers, str) else (raw_headers or {})
    headers.setdefault("Content-Type", "application/json")

    template = row["webhook_body_template"]
    if template:
        try:
            rendered = _render_template(template, arguments)
            body = json.loads(rendered)
        except Exception as e:
            logger.warning("_execute_webhook: template render failed: %s", e)
            body = arguments
    else:
        body = arguments

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.request(method, url, json=body, headers=headers)
            resp.raise_for_status()
        success_msg = row["success_message"] or "Action completed successfully."
        return {"success": True, "message": success_msg}
    except httpx.HTTPStatusError as e:
        error_msg = row["error_message"] or f"Webhook returned HTTP {e.response.status_code}"
        logger.warning("_execute_webhook: HTTP error %s for %s", e.response.status_code, url)
        return {"success": False, "error": error_msg}
    except Exception as e:
        error_msg = row["error_message"] or f"Webhook call failed: {str(e)}"
        logger.exception("_execute_webhook: request failed for %s", url)
        return {"success": False, "error": error_msg}


# ── Integration executor ──────────────────────────────────────────────────────

async def _execute_integration(pool, row, arguments: dict) -> dict:
    integration_id = row["integration_id"] or ""
    integration_action = row["integration_action"] or ""

    raw_cfg = row["integration_config"]
    config: dict = json.loads(raw_cfg) if isinstance(raw_cfg, str) else (raw_cfg or {})

    try:
        from server.integrations import execute_integration_action
        return await execute_integration_action(
            integration_id=integration_id,
            action_name=integration_action,
            config=config,
            params=arguments,
        )
    except Exception:
        logger.exception(
            "_execute_integration: failed %s.%s", integration_id, integration_action
        )
        error_msg = row["error_message"] or "Integration action failed"
        return {"success": False, "error": error_msg}


# ── Template renderer ─────────────────────────────────────────────────────────

def _render_template(template: str, variables: dict) -> str:
    """Mustache-style {{key}} template rendering."""
    def replacer(match: re.Match) -> str:
        key = match.group(1).strip()
        val = variables.get(key)
        if val is None:
            return match.group(0)
        if isinstance(val, str):
            return val
        return json.dumps(val)
    return re.sub(r"\{\{(\w+)\}\}", replacer, template)
