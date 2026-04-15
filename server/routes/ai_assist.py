"""
AI Assist: lightweight GPT utility endpoints for the dashboard.

POST /api/ai/suggest-role-description
  — Generate a chatbot role description for a custom role name using GPT.
    Requires auth. Returns { description: str }.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from server.auth import TokenData, get_current_user
from server.config import get_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ai", tags=["ai_assist"])


class SuggestRoleIn(BaseModel):
    role_name: str = Field(..., min_length=1, max_length=200)


@router.post("/suggest-role-description")
async def suggest_role_description(
    body: SuggestRoleIn,
    _: TokenData = Depends(get_current_user),
) -> dict:
    """Generate a role description for a custom chatbot role using GPT."""
    settings = get_settings()
    if not settings.openai_api_key:
        raise HTTPException(503, detail="AI service unavailable")

    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=settings.openai_api_key, timeout=20)

    prompt = (
        f"Write a concise but detailed system-prompt style role description for a chatbot "
        f"with the role: \"{body.role_name.strip()}\".\n\n"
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
        description = resp.choices[0].message.content.strip()
        return {"description": description}
    except Exception as e:
        logger.exception("suggest-role-description failed: %s", e)
        raise HTTPException(500, detail="Failed to generate description")
