"""
Server-side analytics event logging (v1).

log_event() appends a JSON line to analytics.jsonl in dev and is a no-op in
production — the tool_executions table is the authoritative source of truth for
agentic metrics. Future versions can POST to a real analytics service here.

Events emitted across the codebase:
    agentic_project_created   — bot_type='agentic' project first saved
    tool_registered           — workspace tool created
    tool_executed             — tool call completed (any status)
    confirmation_requested    — requires_confirmation gate triggered
    confirmation_denied       — user rejected a confirmation
    agentic_quota_exceeded    — check_agentic_call_quota fired
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_ENV = os.getenv("ENVIRONMENT", "development").lower()
_ANALYTICS_FILE = Path(__file__).resolve().parent.parent / "analytics.jsonl"


def log_event(event: str, properties: dict[str, Any] | None = None) -> None:
    """Fire-and-forget analytics event.  Never raises."""
    try:
        record = {
            "event": event,
            "ts": datetime.now(timezone.utc).isoformat(),
            **(properties or {}),
        }
        logger.info("analytics event=%s props=%s", event, json.dumps(properties or {}))
        if _ENV != "production":
            with _ANALYTICS_FILE.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record) + "\n")
    except Exception:
        pass  # analytics must never break the request path
