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


# ── Tool list (per-project, in-process cached) ────────────────────────────────

# Tool schemas are large (~340 tokens for built-ins alone + ~100 per custom
# action) but change only when the operator edits a custom action. Cache the
# fully-built list per-project so we don't pay the DB round-trip + JSON parse
# on every chat request. ``invalidate_tools_cache(project_id)`` is called from
# the custom-action CRUD endpoints whenever a tool is added/edited/disabled.
_tools_cache: dict[str, list[dict]] = {}
_TOOLS_CACHE_TTL = 60.0  # seconds — short, so disabling a tool takes effect quickly
_tools_cache_at: dict[str, float] = {}


def invalidate_tools_cache(project_id: UUID | str | None = None) -> None:
    """Drop the cached tool list for a project (or all projects when None)."""
    if project_id is None:
        _tools_cache.clear()
        _tools_cache_at.clear()
        return
    key = str(project_id)
    _tools_cache.pop(key, None)
    _tools_cache_at.pop(key, None)


async def get_tools_for_project(pool, project_id: UUID) -> list[dict]:
    """
    Return OpenAI-format tool list: built-in tools + all active custom actions.
    Custom action function names are prefixed with 'custom_' + the full UUID
    hex (32 chars) to eliminate the 12-char prefix collision risk that the
    earlier `id.hex[:12]` truncation introduced.
    """
    from server.function_tools import BUILT_IN_TOOLS

    cache_key = str(project_id)
    now = time.monotonic()
    cached_at = _tools_cache_at.get(cache_key, 0.0)
    if cache_key in _tools_cache and (now - cached_at) < _TOOLS_CACHE_TTL:
        return _tools_cache[cache_key]

    tools = list(BUILT_IN_TOOLS)

    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT id, name, description, parameters_schema, require_confirmation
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

            # Bug 2 fix (description-side hint): mark confirm-required actions in
            # the description so the LLM knows to ask the user. Combined with the
            # hard skip in execute_custom_action, this gives a polite UX.
            description = row["description"] or ""
            if row.get("require_confirmation"):
                description = f"[REQUIRES USER CONFIRMATION before execution] {description}"

            tools.append({
                "type": "function",
                "function": {
                    # Bug 10 fix: full 32-char hex UUID — no collision risk.
                    # Resulting tool name is 39 chars, well under OpenAI's 64 limit.
                    "name": f"custom_{row['id'].hex}",
                    "description": description,
                    "parameters": schema or {"type": "object", "properties": {}},
                },
            })
    except Exception:
        logger.exception("get_tools_for_project: failed for project %s", project_id)

    _tools_cache[cache_key] = tools
    _tools_cache_at[cache_key] = now
    return tools


# ── Dispatch ──────────────────────────────────────────────────────────────────

async def execute_custom_action(
    pool,
    project_id: UUID,
    action_name: str,
    arguments: dict,
    *,
    confirmed: bool = False,
) -> dict[str, Any]:
    """
    Execute a custom action identified by its generated name (custom_<uuid hex>).
    Returns a result dict sent back to OpenAI as the tool result.

    If the action has require_confirmation=TRUE and ``confirmed`` is False,
    execution is skipped and a stub result is returned instead — this honors
    the UI toggle that previously did nothing (Bug 2).
    """
    id_hex = action_name.removeprefix("custom_")

    # Lookup by exact id first (Bug 10: full hex match avoids prefix collisions),
    # then fall back to prefix match for backwards-compat with rows minted
    # under the old 12-char tool name.
    row = None
    try:
        async with pool.acquire() as conn:
            try:
                action_uuid = UUID(id_hex)
                row = await conn.fetchrow(
                    """SELECT * FROM custom_actions
                       WHERE project_id = $1 AND id = $2 AND active = TRUE""",
                    project_id, action_uuid,
                )
            except ValueError:
                # id_hex isn't a full UUID — old short-name caller; use prefix match
                row = await conn.fetchrow(
                    """SELECT * FROM custom_actions
                       WHERE project_id = $1 AND id::text LIKE $2 AND active = TRUE""",
                    project_id, f"{id_hex}%",
                )
    except Exception:
        logger.exception("execute_custom_action: DB lookup failed for %s", action_name)
        return {"success": False, "error": "Action lookup failed"}

    if not row:
        logger.warning("execute_custom_action: not found — %s project=%s", action_name, project_id)
        return {"success": False, "error": "Action not found"}

    # Bug 2 fix: hard gate on require_confirmation. Until the user explicitly
    # approves (the call site can pass confirmed=True after a UI/Y-N round-trip),
    # the action does NOT execute. The tool result tells the LLM to ask the user.
    if row["require_confirmation"] and not confirmed:
        logger.info(
            "execute_custom_action: confirmation required, skipping action=%s",
            row["id"],
        )
        return {
            "success": False,
            "requires_confirmation": True,
            "action_id": str(row["id"]),
            "action_name": row["name"],
            "arguments": arguments,
            "message": (
                f"This action ({row['name']}) requires user confirmation. "
                "Tell the user what you intend to do and ask them to confirm."
            ),
        }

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

# Cap the response body fed back to the LLM. ~16KB matches the agentic
# executor's truncation policy and keeps prompt tokens bounded.
_MAX_RESPONSE_BYTES = 16 * 1024


async def _execute_webhook(pool, row, arguments: dict) -> dict:
    url = (row["webhook_url"] or "").strip()
    if not url:
        return {"success": False, "error": "Webhook URL is not configured"}

    # Bug 1 + Bug 5 fix: refuse to call non-https or private/reserved targets,
    # even if a row was minted before the validators existed (e.g. directly
    # via SQL). This is the LAST line of defense before httpx fires.
    if not url.startswith("https://"):
        logger.warning("_execute_webhook: refusing non-https URL %r", url)
        return {"success": False, "error": "Webhook URL must use https://"}
    try:
        from server.url_validation import validate_outbound_url
        validate_outbound_url(url)
    except Exception as exc:
        logger.warning("_execute_webhook: SSRF guard rejected %r — %s", url, exc)
        return {"success": False, "error": "Webhook URL is not allowed (private/reserved address)"}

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
        from server.tools.safe_http import safe_request
        resp = await safe_request(
            method,
            url,
            json=body,
            headers=headers,
            timeout=15.0,
            follow_redirects=False,
            max_body_bytes=_MAX_RESPONSE_BYTES * 2,
        )
        resp.raise_for_status()

        # Bug 3 fix: actually return the response body so the LLM can use it
        # for lookup-style actions ("look up order #1234 and tell me the status").
        # Try JSON first for nicer structure, fall back to truncated text.
        try:
            data = resp.json()
            if isinstance(data, str) and len(data) > _MAX_RESPONSE_BYTES:
                data = data[:_MAX_RESPONSE_BYTES] + "…[truncated]"
        except Exception:
            text = resp.text or ""
            if len(text) > _MAX_RESPONSE_BYTES:
                text = text[:_MAX_RESPONSE_BYTES] + "…[truncated]"
            data = text
        success_msg = row["success_message"] or "Action completed successfully."
        return {
            "success": True,
            "status_code": resp.status_code,
            "message": success_msg,
            "data": data,
        }
    except httpx.HTTPStatusError as e:
        error_msg = row["error_message"] or f"Webhook returned HTTP {e.response.status_code}"
        logger.warning("_execute_webhook: HTTP error %s for %s", e.response.status_code, url)
        return {"success": False, "status_code": e.response.status_code, "error": error_msg}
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
    """Mustache-style {{key}} and {{{key}}} template rendering.

    Bug 9 fix: when the surrounding template is JSON, naive string
    substitution corrupts it as soon as a value contains a `"` (or breaks
    keys when a value contains `","`, etc.). Rules:

    - ``{{key}}`` JSON-encodes the value (string → quoted, number/bool/null →
      itself, dict/list → JSON). This is the safe default — drop it inside a
      JSON template anywhere a value goes.
    - ``{{{key}}}`` substitutes the raw value (no encoding). Use only for
      non-JSON contexts like URL paths or plain text.
    """
    def encode(val) -> str:
        if val is None:
            return "null"
        return json.dumps(val) if not isinstance(val, str) else json.dumps(val)

    def safe_replacer(match: re.Match) -> str:
        key = match.group(1).strip()
        if key not in variables:
            return match.group(0)
        return encode(variables[key])

    def raw_replacer(match: re.Match) -> str:
        key = match.group(1).strip()
        if key not in variables:
            return match.group(0)
        val = variables[key]
        return val if isinstance(val, str) else json.dumps(val)

    # Process triple-braces FIRST so the double-brace pass doesn't see them.
    template = re.sub(r"\{\{\{(\w+)\}\}\}", raw_replacer, template)
    return re.sub(r"\{\{(\w+)\}\}", safe_replacer, template)
