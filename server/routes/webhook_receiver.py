"""
Public inbound webhook endpoint for webhook_receiver tools.

POST /api/widget/webhook/{tool_id}
  - No auth required (public URL posted by third-party services).
  - Optional HMAC-SHA256 verification via spec.webhook_secret.
    Signature expected in X-Hub-Signature-256 header as "sha256=<hex>".
  - Stores the event in tool_webhook_events (ring buffer: last 50 per tool).
  - Returns 200 immediately — never blocks on downstream processing.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response

from server.database import get_pool

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Webhook Receiver"])

_RING_BUFFER_SIZE = 50
_MAX_PAYLOAD_BYTES = 256 * 1024  # 256 KB


@router.post("/api/widget/webhook/{tool_id}", status_code=200)
async def receive_webhook(tool_id: UUID, request: Request) -> Response:
    """Accept an inbound webhook event, verify HMAC if configured, and store it."""
    body = await request.body()
    if len(body) > _MAX_PAYLOAD_BYTES:
        raise HTTPException(413, detail="Payload too large")

    try:
        pool = await get_pool()
    except RuntimeError:
        raise HTTPException(503, detail="Database not available")

    # Load tool row to get project_id and optional webhook_secret
    async with pool.acquire() as conn:
        tool_row = await conn.fetchrow(
            "SELECT id, project_id, kind, spec FROM workspace_tools WHERE id = $1 AND enabled = TRUE",
            tool_id,
        )

    if not tool_row or tool_row["kind"] != "webhook_receiver":
        raise HTTPException(404, detail="Webhook tool not found")

    raw_spec = tool_row["spec"]
    spec: dict = json.loads(raw_spec) if isinstance(raw_spec, str) else (raw_spec or {})
    project_id: UUID = tool_row["project_id"]

    # Optional HMAC verification
    webhook_secret: str = (spec.get("webhook_secret") or "").strip()
    if webhook_secret:
        sig_header = request.headers.get("X-Hub-Signature-256", "")
        if not sig_header.startswith("sha256="):
            raise HTTPException(401, detail="Missing or malformed X-Hub-Signature-256 header")
        expected = "sha256=" + hmac.new(
            webhook_secret.encode(), body, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(expected, sig_header):
            raise HTTPException(401, detail="Signature mismatch")

    # Parse payload
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        try:
            payload = json.loads(body)
        except Exception:
            payload = {"raw": body.decode("utf-8", errors="replace")}
    else:
        payload = {"raw": body.decode("utf-8", errors="replace")}

    # Store safe subset of headers (strip auth)
    _strip = {"authorization", "x-hub-signature", "x-hub-signature-256"}
    safe_headers = {
        k: v for k, v in request.headers.items()
        if k.lower() not in _strip
    }

    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO tool_webhook_events (project_id, tool_id, payload, headers)
               VALUES ($1, $2, $3::jsonb, $4::jsonb)""",
            project_id, tool_id,
            json.dumps(payload), json.dumps(safe_headers),
        )
        # Enforce ring buffer: delete oldest events beyond the cap
        await conn.execute(
            """DELETE FROM tool_webhook_events
               WHERE tool_id = $1
                 AND id NOT IN (
                     SELECT id FROM tool_webhook_events
                     WHERE tool_id = $1
                     ORDER BY received_at DESC
                     LIMIT $2
                 )""",
            tool_id, _RING_BUFFER_SIZE,
        )

    logger.info("webhook_receiver: stored event tool_id=%s project=%s", tool_id, project_id)
    return Response(content=json.dumps({"received": True}), media_type="application/json")
