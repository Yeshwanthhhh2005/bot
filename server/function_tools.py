"""
OpenAI function-calling tool definitions and execution for BotPlexus.

Three built-in tools:
  1. escalate_to_human      — triggers a human handoff request
  2. collect_user_info      — captures lead data (name, email, phone, etc.)
  3. suggest_related_topics — surfaces follow-up topics for the user
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)

# ── Tool schemas (OpenAI function format) ─────────────────────────────────────

BUILT_IN_TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "escalate_to_human",
            "description": (
                "Transfer the conversation to a human support agent. "
                "Use this when: the user explicitly asks to speak to a person, human, or agent; "
                "the user is frustrated or upset; or the query is too complex or sensitive "
                "to handle automatically."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {
                        "type": "string",
                        "description": "Brief reason for escalation (e.g. 'User requested human', 'Complex billing complaint')",
                    },
                    "user_message": {
                        "type": "string",
                        "description": "The user's last message that triggered the escalation",
                    },
                },
                "required": ["reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "collect_user_info",
            "description": (
                "Collect contact or lead information from the user. "
                "Use this when the user shares their name, email address, phone number, or company — "
                "or when the context calls for capturing a lead (pricing inquiry, demo request, "
                "newsletter signup, callback request)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name":    {"type": "string", "description": "The user's full name"},
                    "email":   {"type": "string", "description": "The user's email address"},
                    "phone":   {"type": "string", "description": "The user's phone number"},
                    "company": {"type": "string", "description": "The user's company or organization"},
                    "intent":  {
                        "type": "string",
                        "description": "What the user is interested in (e.g. 'pricing', 'demo', 'support', 'callback')",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "suggest_related_topics",
            "description": (
                "Suggest related topics or follow-up questions that may interest the user. "
                "Use this after answering a question to help the user explore more of what "
                "the chatbot can help with."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "topics": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "2–4 related topics or questions the user might find helpful",
                    },
                },
                "required": ["topics"],
            },
        },
    },
]


async def execute_tool(
    tool_name: str,
    tool_args: dict,
    project_id: UUID,
    session_id: UUID | None,
    pool,
) -> dict[str, Any]:
    """Dispatch a built-in tool call and return a result dict sent back to OpenAI."""
    if tool_name == "escalate_to_human":
        return await _handle_escalate(tool_args, project_id, session_id, pool)
    if tool_name == "collect_user_info":
        return await _handle_collect_info(tool_args, project_id, session_id, pool)
    if tool_name == "suggest_related_topics":
        return _handle_suggest_topics(tool_args)
    logger.warning("execute_tool: unknown tool %r", tool_name)
    return {"error": f"Unknown tool: {tool_name}"}


async def _handle_escalate(
    args: dict,
    project_id: UUID,
    session_id: UUID | None,
    pool,
) -> dict:
    reason = (args.get("reason") or "").strip()
    user_message = (args.get("user_message") or "").strip()
    note = f"{reason}: {user_message}" if user_message else reason

    # Pre-flight: plan + toggle + triggers. The LLM might emit this tool call
    # against any agentic project; we must NOT create a handoff_requests row
    # unless the operator has explicitly opted in AND their plan allows it.
    # Returning an error-shaped dict (vs raising) keeps the agentic loop
    # alive — the model sees the failure and can answer the user normally.
    try:
        async with pool.acquire() as conn:
            proj_row = await conn.fetchrow(
                """SELECT user_id, handoff_enabled, handoff_triggers
                   FROM projects WHERE id = $1""",
                project_id,
            )
    except Exception:
        logger.exception("_handle_escalate: project lookup failed")
        return {"status": "error", "message": "Failed to create handoff request"}

    if not proj_row or not proj_row["user_id"]:
        return {"status": "error", "message": "Handoff is not available for this project."}

    # Plan gate — free / trial users never reach the DB insert.
    from server.usage import check_feature_access
    try:
        await check_feature_access(pool, proj_row["user_id"], "handoff")
    except Exception:
        # check_feature_access raises HTTPException(402) on disallow; convert
        # to a clean tool-result dict so the agentic loop can continue.
        return {
            "status": "error",
            "message": "Human handoff is not available on this plan.",
        }

    # Toggle gate — schema default is FALSE, so this is the canonical check
    # that protects every project where the operator hasn't enabled handoff.
    if not bool(proj_row["handoff_enabled"]):
        return {
            "status": "error",
            "message": "Handoff is not enabled for this bot.",
        }

    # Trigger-list gate — matches the SSE sentinel path and the widget endpoint
    # so all three creation paths agree on the precondition.
    raw_triggers = proj_row["handoff_triggers"]
    if isinstance(raw_triggers, str):
        try:
            raw_triggers = json.loads(raw_triggers)
        except json.JSONDecodeError:
            raw_triggers = []
    if not [t for t in (raw_triggers or []) if str(t).strip()]:
        return {
            "status": "error",
            "message": "Handoff has no triggers configured.",
        }

    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO handoff_requests (project_id, session_id, user_message, status)
                   VALUES ($1, $2, $3, 'pending')""",
                project_id, session_id, note,
            )
    except Exception:
        logger.exception("_handle_escalate: DB insert failed")
        return {"status": "error", "message": "Failed to create handoff request"}

    logger.info(
        "escalate_to_human: handoff created project=%s session=%s", project_id, session_id
    )

    # Notify the project owner (fire-and-forget)
    try:
        async with pool.acquire() as conn:
            owner_row = await conn.fetchrow(
                """SELECT p.name AS project_name, u.email AS owner_email
                   FROM projects p
                   JOIN users u ON u.id = p.user_id
                   WHERE p.id = $1""",
                project_id,
            )
        if owner_row and owner_row["owner_email"]:
            from server.config import get_settings
            from server.email import render_handoff_notification, send_email
            base_url = (get_settings().base_url or "").rstrip("/")
            subject, html = render_handoff_notification(
                owner_row["project_name"] or "your project",
                note,
                f"{base_url}/dashboard",
            )
            asyncio.create_task(send_email(owner_row["owner_email"], subject, html))
    except Exception:
        logger.warning("_handle_escalate: failed to schedule handoff email", exc_info=True)

    return {
        "status": "success",
        "message": "A human agent has been notified and will be with you shortly.",
    }


async def _handle_collect_info(
    args: dict,
    project_id: UUID,
    session_id: UUID | None,
    pool,
) -> dict:
    name    = (args.get("name")    or "").strip() or None
    email   = (args.get("email")   or "").strip() or None
    phone   = (args.get("phone")   or "").strip() or None
    company = (args.get("company") or "").strip() or None
    intent  = (args.get("intent")  or "").strip() or None

    if not any([name, email, phone, company]):
        return {"status": "no_data", "message": "No contact information provided"}

    try:
        async with pool.acquire() as conn:
            # Dedupe by session: if the bot calls collect_user_info twice in the
            # same session (user corrects their company, etc.), update the
            # existing lead instead of creating a duplicate. New non-null values
            # win; existing values are preserved when the new call omits a field.
            existing_id = None
            if session_id:
                existing = await conn.fetchrow(
                    "SELECT id FROM leads WHERE project_id = $1 AND session_id = $2 ORDER BY created_at DESC LIMIT 1",
                    project_id, session_id,
                )
                existing_id = existing["id"] if existing else None
            if existing_id:
                await conn.execute(
                    """UPDATE leads SET
                           name    = COALESCE($1, name),
                           email   = COALESCE($2, email),
                           phone   = COALESCE($3, phone),
                           company = COALESCE($4, company),
                           intent  = COALESCE($5, intent)
                       WHERE id = $6""",
                    name, email, phone, company, intent, existing_id,
                )
            else:
                await conn.execute(
                    """INSERT INTO leads (project_id, session_id, name, email, phone, company, intent)
                       VALUES ($1, $2, $3, $4, $5, $6, $7)""",
                    project_id, session_id, name, email, phone, company, intent,
                )
            if session_id:
                meta: dict = {}
                if name:    meta["name"]    = name
                if email:   meta["email"]   = email
                if phone:   meta["phone"]   = phone
                if company: meta["company"] = company
                if intent:  meta["intent"]  = intent
                await conn.execute(
                    "UPDATE chat_sessions SET metadata = metadata || $1::jsonb WHERE id = $2",
                    json.dumps(meta), session_id,
                )
    except Exception:
        logger.exception("_handle_collect_info: DB insert failed")
        return {"status": "error", "message": "Failed to save contact information"}

    logger.info("collect_user_info: lead saved project=%s", project_id)

    # Notify the project owner (fire-and-forget)
    try:
        async with pool.acquire() as conn:
            owner_row = await conn.fetchrow(
                """SELECT p.name AS project_name, u.email AS owner_email
                   FROM projects p
                   JOIN users u ON u.id = p.user_id
                   WHERE p.id = $1""",
                project_id,
            )
        if owner_row and owner_row["owner_email"]:
            from server.config import get_settings
            from server.email import render_lead_notification, send_email
            base_url = (get_settings().base_url or "").rstrip("/")
            lead = {
                "name": name, "email": email, "phone": phone,
                "company": company, "intent": intent,
            }
            subject, html = render_lead_notification(
                owner_row["project_name"] or "your project",
                lead,
                f"{base_url}/dashboard",
            )
            asyncio.create_task(send_email(owner_row["owner_email"], subject, html))
    except Exception:
        logger.warning("_handle_collect_info: failed to schedule lead email", exc_info=True)

    return {"status": "success", "message": "Contact information saved successfully."}


def _handle_suggest_topics(args: dict) -> dict:
    topics = args.get("topics", [])
    return {"status": "success", "topics": topics} if topics else {"status": "no_topics", "topics": []}
