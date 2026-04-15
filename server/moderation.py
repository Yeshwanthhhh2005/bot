"""
Content moderation using OpenAI's Moderation API (free, no token cost).
Used by the widget pipeline when moderation_level != 'off'.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# Categories that are considered "severe" — blocked even in 'low' mode
_SEVERE_CATEGORIES = frozenset({
    "sexual/minors",
    "self-harm",
    "self_harm",
    "violence/graphic",
    "violence_graphic",
})


async def check_moderation(text: str) -> dict:
    """
    Check *text* against OpenAI's free moderation endpoint.

    Returns:
        {
            "flagged": bool,
            "categories": list[str],   # names of triggered categories
            "severe": bool,            # True if any severe category is triggered
        }

    Never raises — returns {"flagged": False, ...} on any error.
    """
    try:
        from openai import AsyncOpenAI
        from server.config import get_settings
        client = AsyncOpenAI(api_key=get_settings().openai_api_key)
        response = await client.moderations.create(input=text)
        result = response.results[0]
        flagged_cats = [
            cat for cat, val in result.categories.model_dump().items() if val
        ]
        severe = any(c in _SEVERE_CATEGORIES for c in flagged_cats)
        return {
            "flagged": result.flagged,
            "categories": flagged_cats,
            "severe": severe,
        }
    except Exception as exc:
        logger.warning("check_moderation: API call failed: %s", exc)
        return {"flagged": False, "categories": [], "severe": False}
