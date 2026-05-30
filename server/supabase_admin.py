"""Server-side Supabase Admin API helpers.

Used by the admin console to fully delete a user (Supabase auth row + local
Postgres rows). Requires SUPABASE_SERVICE_ROLE_KEY (service-role JWT) and
VITE_SUPABASE_URL to be set in the environment.

The service-role key bypasses all RLS — keep it server-only and never expose
it to the browser bundle.
"""
from __future__ import annotations

import logging
import os
from uuid import UUID

import httpx

logger = logging.getLogger(__name__)


def _supabase_admin_url() -> str | None:
    base = (os.getenv("VITE_SUPABASE_URL") or "").strip().rstrip("/")
    return f"{base}/auth/v1/admin/users" if base else None


def _service_role_key() -> str | None:
    return (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip() or None


async def delete_supabase_auth_user(user_id: UUID) -> tuple[bool, str]:
    """Delete a Supabase auth user by ID.

    Returns ``(ok, message)``. ``ok`` is True when the user is gone from
    Supabase (either we deleted them or they were already missing → 404).
    Non-ok cases:
      * Missing env config (key or URL) — caller should refuse the delete.
      * Network / unexpected status — caller should refuse the delete so the
        admin can retry; the local Postgres row stays put.
    """
    url = _supabase_admin_url()
    key = _service_role_key()
    if not url or not key:
        return False, (
            "SUPABASE_SERVICE_ROLE_KEY or VITE_SUPABASE_URL not set — cannot "
            "delete the Supabase auth user. Refusing to delete the local row "
            "to avoid leaving an orphan Supabase account."
        )

    target = f"{url}/{user_id}"
    headers = {
        "Authorization": f"Bearer {key}",
        "apikey": key,
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.delete(target, headers=headers)
    except httpx.RequestError as exc:
        logger.warning("supabase admin delete: network error for %s: %s", user_id, exc)
        return False, f"Supabase delete network error: {exc}"

    if resp.status_code in (200, 204):
        logger.info("supabase admin delete: ok user_id=%s", user_id)
        return True, "deleted"
    if resp.status_code == 404:
        # Already gone — treat as success so we proceed to delete the local row.
        logger.info("supabase admin delete: 404 (already gone) user_id=%s", user_id)
        return True, "already_absent"

    body = (resp.text or "").strip()[:200]
    logger.warning(
        "supabase admin delete: unexpected status=%s user_id=%s body=%s",
        resp.status_code, user_id, body,
    )
    return False, f"Supabase returned {resp.status_code}: {body}"
