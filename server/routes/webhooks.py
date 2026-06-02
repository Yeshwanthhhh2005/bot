"""
Webhook management routes.
POST   /api/projects/{project_id}/webhooks
GET    /api/projects/{project_id}/webhooks
PUT    /api/projects/{project_id}/webhooks/{webhook_id}
DELETE /api/projects/{project_id}/webhooks/{webhook_id}
POST   /api/projects/{project_id}/webhooks/{webhook_id}/test
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from server.auth import TokenData, get_current_user
from server.database import get_pool
from server.usage import get_plan_for_user
from server.webhooks import get_webhook_limit

router = APIRouter(prefix="/api/projects", tags=["webhooks"])

_ALLOWED_TRIGGERS = {
    "on_handoff", "on_low_confidence", "on_keyword",
    "on_new_conversation", "on_conversation_end", "on_negative_feedback",
}


# ── Pydantic models ───────────────────────────────────────────────────────────

class WebhookIn(BaseModel):
    name: str = Field(..., max_length=200, description="Display name for the webhook", example="Notify Slack on Handoff")
    description: str | None = Field(None, max_length=1000, description="Optional description")
    trigger_type: str = Field(..., description="Event that fires this webhook")
    trigger_config: dict = Field(default_factory=dict, description="Trigger-specific configuration")
    webhook_url: str = Field(..., max_length=2000, description="HTTPS URL to POST/PUT")
    webhook_method: str = Field("POST", description="HTTP method: POST or PUT")
    webhook_headers: dict = Field(default_factory=dict, description="Custom HTTP headers")


class WebhookUpdate(BaseModel):
    name: str | None = Field(None, max_length=200)
    description: str | None = None
    trigger_type: str | None = None
    trigger_config: dict | None = None
    webhook_url: str | None = Field(None, max_length=2000)
    webhook_method: str | None = None
    webhook_headers: dict | None = None
    active: bool | None = None


class WebhookOut(BaseModel):
    id: UUID
    project_id: UUID
    name: str
    description: str | None
    trigger_type: str
    trigger_config: dict
    webhook_url: str
    webhook_method: str
    webhook_headers: dict
    active: bool
    last_triggered_at: str | None
    trigger_count: int
    last_error: str | None
    created_at: str
    updated_at: str


class WebhookTestOut(BaseModel):
    success: bool
    status_code: int | None = None
    response_time_ms: int | None = None
    error: str | None = None


class WebhookDeliveryOut(BaseModel):
    id: UUID
    webhook_action_id: UUID
    status: str          # pending | delivered | failed
    attempts: int
    next_retry_at: str | None
    last_error: str | None
    created_at: str


# ── Helpers ───────────────────────────────────────────────────────────────────

def _validate_webhook_in(body: WebhookIn) -> None:
    from server.url_validation import validate_outbound_url
    if body.trigger_type not in _ALLOWED_TRIGGERS:
        raise HTTPException(400, detail=f"trigger_type must be one of: {', '.join(sorted(_ALLOWED_TRIGGERS))}")
    if not body.webhook_url.startswith("https://"):
        raise HTTPException(400, detail="webhook_url must start with https://")
    validate_outbound_url(body.webhook_url)
    if body.webhook_method.upper() not in ("POST", "PUT"):
        raise HTTPException(400, detail="webhook_method must be POST or PUT")
    if body.trigger_type == "on_keyword":
        kws = body.trigger_config.get("keywords", [])
        if not isinstance(kws, list) or len(kws) == 0:
            raise HTTPException(400, detail="on_keyword trigger requires trigger_config.keywords (non-empty list)")


def _row_to_out(row) -> WebhookOut:
    tc = row["trigger_config"]
    if isinstance(tc, str):
        import json
        tc = json.loads(tc)
    wh = row["webhook_headers"]
    if isinstance(wh, str):
        import json
        wh = json.loads(wh)
    return WebhookOut(
        id=row["id"],
        project_id=row["project_id"],
        name=row["name"],
        description=row["description"],
        trigger_type=row["trigger_type"],
        trigger_config=tc or {},
        webhook_url=row["webhook_url"],
        webhook_method=row["webhook_method"],
        webhook_headers=wh or {},
        active=bool(row["active"]),
        last_triggered_at=row["last_triggered_at"].isoformat() if row["last_triggered_at"] else None,
        trigger_count=int(row["trigger_count"]),
        last_error=row["last_error"],
        created_at=row["created_at"].isoformat(),
        updated_at=row["updated_at"].isoformat(),
    )


async def _assert_project_owner(conn, project_id: UUID, user_id: UUID) -> None:
    row = await conn.fetchrow(
        "SELECT id FROM projects WHERE id = $1 AND user_id = $2", project_id, user_id
    )
    if not row:
        raise HTTPException(404, detail="Project not found")


# ── Routes ────────────────────────────────────────────────────────────────────

@router.post("/{project_id}/webhooks", response_model=WebhookOut, status_code=201)
async def create_webhook(
    project_id: UUID,
    body: WebhookIn,
    current_user: TokenData = Depends(get_current_user),
) -> WebhookOut:
    """Create a new webhook action for a project."""
    import json
    _validate_webhook_in(body)
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    async with pool.acquire() as conn:
        await _assert_project_owner(conn, project_id, current_user.user_id)

        # Plan limit check (bypassed in dev when MOCK_BILLING=true so paid
        # features can be exercised end-to-end without a real subscription).
        import os as _os
        _mock_billing = _os.getenv("MOCK_BILLING", "false").lower() in ("1", "true", "yes")
        if not _mock_billing:
            plan = await get_plan_for_user(pool, current_user.user_id)
            limit = get_webhook_limit(plan.get("id", "free"))
            if limit == 0:
                raise HTTPException(402, detail="Upgrade to Growth plan or higher to use webhooks")
            count_row = await conn.fetchrow(
                "SELECT COUNT(*) AS c FROM webhook_actions WHERE project_id = $1", project_id
            )
            if int(count_row["c"]) >= limit:
                raise HTTPException(402, detail=f"Webhook limit reached ({limit}) for your plan")

        row = await conn.fetchrow(
            """INSERT INTO webhook_actions
               (project_id, name, description, trigger_type, trigger_config,
                webhook_url, webhook_method, webhook_headers)
               VALUES ($1,$2,$3,$4,$5::jsonb,$6,$7,$8::jsonb)
               RETURNING *""",
            project_id, body.name, body.description, body.trigger_type,
            json.dumps(body.trigger_config), body.webhook_url,
            body.webhook_method.upper(), json.dumps(body.webhook_headers),
        )
    return _row_to_out(row)


@router.get("/{project_id}/webhooks", response_model=list[WebhookOut])
async def list_webhooks(
    project_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> list[WebhookOut]:
    """List all webhooks for a project."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        await _assert_project_owner(conn, project_id, current_user.user_id)
        rows = await conn.fetch(
            "SELECT * FROM webhook_actions WHERE project_id = $1 ORDER BY created_at DESC",
            project_id,
        )
    return [_row_to_out(r) for r in rows]


@router.put("/{project_id}/webhooks/{webhook_id}", response_model=WebhookOut)
async def update_webhook(
    project_id: UUID,
    webhook_id: UUID,
    body: WebhookUpdate,
    current_user: TokenData = Depends(get_current_user),
) -> WebhookOut:
    """Partially update a webhook (any field is optional)."""
    import json
    from server.url_validation import validate_outbound_url
    if body.trigger_type is not None and body.trigger_type not in _ALLOWED_TRIGGERS:
        raise HTTPException(400, detail=f"trigger_type must be one of: {', '.join(sorted(_ALLOWED_TRIGGERS))}")
    if body.webhook_url is not None:
        if not body.webhook_url.startswith("https://"):
            raise HTTPException(400, detail="webhook_url must start with https://")
        validate_outbound_url(body.webhook_url)
    if body.webhook_method is not None and body.webhook_method.upper() not in ("POST", "PUT"):
        raise HTTPException(400, detail="webhook_method must be POST or PUT")

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    async with pool.acquire() as conn:
        await _assert_project_owner(conn, project_id, current_user.user_id)
        existing = await conn.fetchrow(
            "SELECT * FROM webhook_actions WHERE id = $1 AND project_id = $2",
            webhook_id, project_id,
        )
        if not existing:
            raise HTTPException(404, detail="Webhook not found")

        updates: dict[str, Any] = {}
        if body.name        is not None: updates["name"]           = body.name
        if body.description is not None: updates["description"]    = body.description
        if body.trigger_type is not None: updates["trigger_type"]  = body.trigger_type
        if body.trigger_config is not None: updates["trigger_config"] = json.dumps(body.trigger_config)
        if body.webhook_url  is not None: updates["webhook_url"]   = body.webhook_url
        if body.webhook_method is not None: updates["webhook_method"] = body.webhook_method.upper()
        if body.webhook_headers is not None: updates["webhook_headers"] = json.dumps(body.webhook_headers)
        if body.active is not None: updates["active"] = body.active

        if not updates:
            return _row_to_out(existing)

        updates["updated_at"] = datetime.now(timezone.utc)
        set_clause = ", ".join(
            f"{col} = ${i + 2}" for i, col in enumerate(updates.keys())
        )
        values = list(updates.values())
        row = await conn.fetchrow(
            f"UPDATE webhook_actions SET {set_clause} WHERE id = $1 RETURNING *",
            webhook_id, *values,
        )
    return _row_to_out(row)


@router.delete("/{project_id}/webhooks/{webhook_id}", status_code=204, response_class=Response)
async def delete_webhook(
    project_id: UUID,
    webhook_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> Response:
    """Delete a webhook."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")
    async with pool.acquire() as conn:
        await _assert_project_owner(conn, project_id, current_user.user_id)
        result = await conn.execute(
            "DELETE FROM webhook_actions WHERE id = $1 AND project_id = $2",
            webhook_id, project_id,
        )
    if result == "DELETE 0":
        raise HTTPException(404, detail="Webhook not found")
    return Response(status_code=204)


@router.post("/{project_id}/webhooks/{webhook_id}/test", response_model=WebhookTestOut)
async def test_webhook(
    project_id: UUID,
    webhook_id: UUID,
    current_user: TokenData = Depends(get_current_user),
) -> WebhookTestOut:
    """Fire a test payload to the webhook URL and return the result."""
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    async with pool.acquire() as conn:
        await _assert_project_owner(conn, project_id, current_user.user_id)
        row = await conn.fetchrow(
            "SELECT webhook_url, webhook_method, webhook_headers FROM webhook_actions WHERE id = $1 AND project_id = $2",
            webhook_id, project_id,
        )
    if not row:
        raise HTTPException(404, detail="Webhook not found")

    headers: dict[str, str] = {"Content-Type": "application/json"}
    wh = row["webhook_headers"] or {}
    for k, v in wh.items():
        headers[str(k)] = str(v)

    test_payload = {
        "event": "test",
        "project_id": str(project_id),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": {
            "question": "Test question from BotPlexus",
            "answer": "Test answer from BotPlexus",
            "confidence": 0.5,
            "session_id": "test-session-id",
        },
    }

    from server.url_validation import validate_outbound_url
    try:
        validate_outbound_url(row["webhook_url"])
    except Exception as exc:
        return WebhookTestOut(success=False, status_code=None, response_time_ms=None, error=f"Invalid URL: {exc}")

    t0 = time.monotonic()
    try:
        from server.tools.safe_http import SafeHTTPError, safe_request
        try:
            resp = await safe_request(
                "PUT" if row["webhook_method"].upper() == "PUT" else "POST",
                row["webhook_url"],
                json=test_payload,
                headers=headers,
                timeout=10.0,
                follow_redirects=False,
                max_body_bytes=64 * 1024,
            )
        except SafeHTTPError as exc:
            return WebhookTestOut(success=False, status_code=None, response_time_ms=None, error=f"URL blocked: {exc}")
        elapsed = int((time.monotonic() - t0) * 1000)
        return WebhookTestOut(
            success=resp.is_success,
            status_code=resp.status_code,
            response_time_ms=elapsed,
            error=None if resp.is_success else f"HTTP {resp.status_code}",
        )
    except Exception as exc:
        elapsed = int((time.monotonic() - t0) * 1000)
        return WebhookTestOut(success=False, response_time_ms=elapsed, error=str(exc)[:300])


@router.get("/{project_id}/webhooks/{webhook_id}/logs", response_model=list[WebhookDeliveryOut])
async def get_webhook_logs(
    project_id: UUID,
    webhook_id: UUID,
    limit: int = 50,
    current_user: TokenData = Depends(get_current_user),
) -> list[WebhookDeliveryOut]:
    """Return the most recent delivery attempts for a webhook (newest first)."""
    if limit < 1 or limit > 200:
        raise HTTPException(400, detail="limit must be between 1 and 200")
    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    async with pool.acquire() as conn:
        await _assert_project_owner(conn, project_id, current_user.user_id)
        # Confirm the webhook belongs to this project
        exists = await conn.fetchval(
            "SELECT id FROM webhook_actions WHERE id = $1 AND project_id = $2",
            webhook_id, project_id,
        )
        if not exists:
            raise HTTPException(404, detail="Webhook not found")

        rows = await conn.fetch(
            """SELECT id, webhook_action_id, status, attempts,
                      next_retry_at, last_error, created_at
               FROM webhook_deliveries
               WHERE webhook_action_id = $1
               ORDER BY created_at DESC
               LIMIT $2""",
            webhook_id, limit,
        )

    return [
        WebhookDeliveryOut(
            id=r["id"],
            webhook_action_id=r["webhook_action_id"],
            status=r["status"],
            attempts=r["attempts"],
            next_retry_at=r["next_retry_at"].isoformat() if r["next_retry_at"] else None,
            last_error=r["last_error"],
            created_at=r["created_at"].isoformat(),
        )
        for r in rows
    ]
