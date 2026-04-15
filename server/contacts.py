"""
Cross-channel contact identity resolution.

resolve_contact() finds an existing contact for a project by matching email or
phone (normalised), or by matching the channel+channel_user_id pair stored in
the session metadata.  If no match is found a new contact row is created.

Designed to be called fire-and-forget inside an asyncio.create_task(); it
never raises so a failure won't break the query pipeline.
"""
from __future__ import annotations

import logging
import re
from typing import Optional
from uuid import UUID

logger = logging.getLogger(__name__)


# ── Phone normalisation ───────────────────────────────────────────────────────

def _normalize_phone(phone: str) -> str:
    """Strip everything except digits and a leading +."""
    phone = phone.strip()
    digits = re.sub(r"[^\d+]", "", phone)
    # Keep leading + if present; remove duplicate +
    if digits.startswith("+"):
        return "+" + re.sub(r"\D", "", digits[1:])
    return re.sub(r"\D", "", digits)


# ── Core resolution ───────────────────────────────────────────────────────────

async def resolve_contact(
    pool,
    project_id: UUID,
    *,
    email: Optional[str] = None,
    phone: Optional[str] = None,
    name: Optional[str] = None,
    channel: Optional[str] = None,
    channel_user_id: Optional[str] = None,
    session_id: Optional[UUID] = None,
) -> Optional[UUID]:
    """
    Find or create a contact for the given project.

    Matching priority:
      1. Email (case-insensitive) if provided and non-empty.
      2. Normalised phone if provided and non-empty.
      3. channel_user_id stored in channel_session_map for this channel.

    After resolving, links the contact to `session_id` (chat_sessions and
    channel_session_map) if provided.

    Returns the contact UUID or None on any error.
    """
    try:
        norm_email = email.strip().lower() if email and email.strip() else None
        norm_phone = _normalize_phone(phone) if phone and phone.strip() else None

        async with pool.acquire() as conn:
            contact_id: Optional[UUID] = None

            # ── 1. Match by email ─────────────────────────────────────────────
            if norm_email and not contact_id:
                row = await conn.fetchrow(
                    "SELECT id FROM contacts WHERE project_id = $1 AND email = $2",
                    project_id, norm_email,
                )
                if row:
                    contact_id = row["id"]

            # ── 2. Match by phone ─────────────────────────────────────────────
            if norm_phone and not contact_id:
                row = await conn.fetchrow(
                    "SELECT id FROM contacts WHERE project_id = $1 AND phone = $2",
                    project_id, norm_phone,
                )
                if row:
                    contact_id = row["id"]

            # ── 3. Match by channel_user_id (via channel_session_map) ─────────
            if channel and channel_user_id and not contact_id:
                row = await conn.fetchrow(
                    """SELECT c.contact_id FROM channel_session_map c
                       WHERE c.project_id = $1
                         AND c.channel = $2
                         AND c.channel_user_id = $3
                         AND c.contact_id IS NOT NULL
                       LIMIT 1""",
                    project_id, channel, channel_user_id,
                )
                if row:
                    contact_id = row["contact_id"]

            # ── Create new contact if still unresolved ────────────────────────
            if contact_id is None:
                row = await conn.fetchrow(
                    """INSERT INTO contacts (project_id, email, phone, name)
                       VALUES ($1, $2, $3, $4)
                       RETURNING id""",
                    project_id, norm_email, norm_phone, name,
                )
                contact_id = row["id"]
            else:
                # Update any newly-known fields on the existing contact
                updates = []
                params: list = [contact_id]
                if norm_email:
                    params.append(norm_email)
                    updates.append(f"email = COALESCE(email, ${len(params)})")
                if norm_phone:
                    params.append(norm_phone)
                    updates.append(f"phone = COALESCE(phone, ${len(params)})")
                if name:
                    params.append(name)
                    updates.append(f"name = COALESCE(name, ${len(params)})")
                updates.append("last_seen_at = now()")
                if updates:
                    await conn.execute(
                        f"UPDATE contacts SET {', '.join(updates)} WHERE id = $1",
                        *params,
                    )

            # ── Link contact to session ───────────────────────────────────────
            if session_id and contact_id:
                await conn.execute(
                    "UPDATE chat_sessions SET contact_id = $1 WHERE id = $2 AND contact_id IS NULL",
                    contact_id, session_id,
                )
                if channel and channel_user_id:
                    await conn.execute(
                        """UPDATE channel_session_map
                           SET contact_id = $1
                           WHERE project_id = $2 AND channel = $3
                             AND channel_user_id = $4 AND contact_id IS NULL""",
                        contact_id, project_id, channel, channel_user_id,
                    )

            return contact_id

    except Exception:
        logger.exception(
            "resolve_contact: failed for project_id=%s email=%s phone=%s",
            project_id, email, phone,
        )
        return None
