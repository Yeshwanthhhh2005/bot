"""
Phase 6: Settings API — read-only status for dashboard (e.g. OpenAI key configured).
No secrets exposed. Authentication not in scope.
"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from server.config import get_settings

router = APIRouter(prefix="/api/settings", tags=["settings"])


class SettingsStatusOut(BaseModel):
    openai_configured: bool
    environment: str


@router.get("/status", response_model=SettingsStatusOut)
async def get_settings_status() -> SettingsStatusOut:
    """Phase 6: return whether OpenAI key is set and environment (no secrets)."""
    s = get_settings()
    key = getattr(s, "openai_api_key", "") or ""
    env = getattr(s, "environment", "development") or "development"
    return SettingsStatusOut(
        openai_configured=bool(key.strip()),
        environment=env,
    )
