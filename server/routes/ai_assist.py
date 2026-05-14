"""
AI Assist: lightweight GPT utility endpoints for the dashboard.

POST /api/ai/suggest-role-description
  — Generate a chatbot role description for a custom role name using GPT.
    Requires a dashboard login (not API-key auth — this endpoint costs real
    OpenAI tokens). Per-user throttled. Returns { description: str }.
"""
from __future__ import annotations

import logging
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from server.auth import TokenData, require_dashboard_session
from server.config import get_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ai", tags=["ai_assist"])


# Bug 2 fix: per-user throttle. Without it, a leaked dashboard token (or a
# bored user click-spamming "AI Write") could burn the project owner's OpenAI
# budget. The cap is generous enough for genuine interactive use.
_THROTTLE_INTERVAL_SEC = 5
_last_call: dict[str, float] = {}


def _sanitize_role_name(name: str) -> str:
    """Strip control chars + collapse whitespace. The cleaned value is dropped
    into the GPT user prompt; keeping it tight avoids accidental injection of
    multi-line "you are now an evil bot" payloads via the role_name field."""
    if not name:
        return ""
    cleaned = "".join(
        ch for ch in name if ch == " " or (ord(ch) >= 0x20 and ord(ch) != 0x7F)
    )
    cleaned = " ".join(cleaned.split())  # collapse runs of whitespace
    return cleaned[:200]


class SuggestRoleIn(BaseModel):
    role_name: str = Field(..., min_length=1, max_length=200)


@router.post("/suggest-role-description")
async def suggest_role_description(
    body: SuggestRoleIn,
    current_user: TokenData = Depends(require_dashboard_session),
) -> dict:
    """Generate a role description for a custom chatbot role using GPT."""
    settings = get_settings()
    if not settings.openai_api_key:
        raise HTTPException(503, detail="AI service unavailable")

    # Bug 2: per-user throttle
    uid = str(current_user.user_id)
    now = time.monotonic()
    last = _last_call.get(uid, 0.0)
    if now - last < _THROTTLE_INTERVAL_SEC:
        wait = int(_THROTTLE_INTERVAL_SEC - (now - last)) + 1
        raise HTTPException(
            status_code=429,
            detail=f"Slow down — please wait {wait}s before requesting another AI description.",
            headers={"Retry-After": str(wait)},
        )
    _last_call[uid] = now

    # Bug 8: sanitize before interpolation
    role_name = _sanitize_role_name(body.role_name)
    if not role_name:
        raise HTTPException(400, detail="role_name cannot be empty after sanitization")

    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=settings.openai_api_key, timeout=20)

    prompt = (
        f"Write a concise but detailed system-prompt style role description for a chatbot "
        f"with the role: \"{role_name}\".\n\n"
        "The description should:\n"
        "- Be 3-5 sentences\n"
        "- Define the chatbot's purpose, tone, and key responsibilities\n"
        "- Be written in second person (\"You are...\")\n"
        "- Be practical and ready to use as a system prompt\n\n"
        "Return only the description, no preamble or labels."
    )

    try:
        resp = await client.chat.completions.create(
            model=settings.chat_model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=300,
            temperature=0.7,
        )
        description = (resp.choices[0].message.content or "").strip()
        return {"description": description}
    except Exception as e:
        logger.exception("suggest-role-description failed: %s", e)
        raise HTTPException(500, detail="Failed to generate description")
