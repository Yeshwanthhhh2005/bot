"""Admin: email marketing / outreach campaigns.

Import a recipient list, compose an HTML email, and drip-send it with a per-day
cap. Guardrails baked in so a bulk send can't torch the sending domain:
  • global suppression list — checked at import AND at send time
  • a mandatory unsubscribe link on every email (public endpoint below)
  • a per-campaign daily cap + a small inter-send delay (polite drip)
  • full per-recipient status tracking (pending/sent/failed/skipped/unsubscribed)

Sending is batch-per-request on purpose: Cloud Run only guarantees CPU during a
request, so a long-lived background loop would be throttled. The admin UI calls
``/send-batch`` repeatedly while a campaign is "sending", which gives live
progress and clean resumability if an instance recycles.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, EmailStr, Field

from server.admin_auth import AdminCaller, require_roles
from server.database import get_pool
from server.email import render_marketing_email, send_email_tracked

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/marketing", tags=["admin-marketing"])
public_router = APIRouter(prefix="/api/marketing", tags=["marketing-public"])

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
BATCH_SIZE = 25          # recipients processed per /send-batch call
INTER_SEND_DELAY = 0.25  # seconds between individual sends


def _base_url() -> str:
    return (os.getenv("PUBLIC_BASE_URL") or "https://botplexus.com").rstrip("/")


def _email_enabled() -> bool:
    from server.config import get_settings
    s = get_settings()
    # Brevo is the live provider; Resend is the legacy fallback. Either one being
    # configured means we can send. (Previously this only checked RESEND_API_KEY,
    # so after the switch to Brevo the Marketing panel wrongly reported email as
    # OFF and disabled the Send button even though sending worked via Brevo.)
    return bool((s.brevo_api_key or "").strip() or (s.resend_api_key or "").strip())


def _merge(text: str, name: str, email: str) -> str:
    first = (name or "").strip().split(" ")[0] if name else ""
    return (
        (text or "")
        .replace("{{first_name}}", first or "there")
        .replace("{{name}}", name or "there")
        .replace("{{email}}", email)
    )


def _parse_recipients(raw: str) -> tuple[list[tuple[str, str]], int, int]:
    """Parse pasted lines of ``email[,;\\t]name`` into (rows, invalid, in-payload dups)."""
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    invalid = 0
    dups = 0
    for line in (raw or "").replace("\r", "").split("\n"):
        line = line.strip()
        if not line:
            continue
        parts = re.split(r"[,;\t]", line, maxsplit=1)
        email = parts[0].strip().lower()
        name = parts[1].strip() if len(parts) > 1 else ""
        if email in ("email", "e-mail", "mail", "emails"):  # header row
            continue
        if not _EMAIL_RE.match(email):
            invalid += 1
            continue
        if email in seen:
            dups += 1
            continue
        seen.add(email)
        out.append((email, name[:200]))
    return out, invalid, dups


# ── status ───────────────────────────────────────────────────────────────────
@router.get("/status")
async def marketing_status(_c: AdminCaller = Depends(require_roles("super_admin"))) -> dict:
    from server.config import get_settings
    s = get_settings()
    return {
        "email_enabled": _email_enabled(),
        "from_email": s.from_email,
        "base_url": _base_url(),
    }


# ── campaigns ────────────────────────────────────────────────────────────────
class CampaignIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    subject: str = Field(..., min_length=1, max_length=300)
    body_html: str = Field("", max_length=50_000)
    from_name: str = Field("BotPlexus", min_length=1, max_length=120)
    daily_cap: int = Field(200, ge=1, le=5000)


@router.get("/campaigns")
async def list_campaigns(_c: AdminCaller = Depends(require_roles("super_admin"))) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT c.id, c.name, c.subject, c.from_name, c.status, c.daily_cap,
                   c.sent_today, c.created_at,
                   (SELECT count(*) FROM email_recipients r WHERE r.campaign_id = c.id)                       AS total,
                   (SELECT count(*) FROM email_recipients r WHERE r.campaign_id = c.id AND r.status='sent')   AS sent,
                   (SELECT count(*) FROM email_recipients r WHERE r.campaign_id = c.id AND r.status='pending') AS pending,
                   (SELECT count(*) FROM email_recipients r WHERE r.campaign_id = c.id AND r.status='failed')  AS failed
            FROM   email_campaigns c
            ORDER  BY c.created_at DESC
            """
        )
    return {"campaigns": [dict(r) for r in rows], "email_enabled": _email_enabled()}


@router.post("/campaigns", status_code=201)
async def create_campaign(body: CampaignIn, caller: AdminCaller = Depends(require_roles("super_admin"))) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO email_campaigns (name, subject, body_html, from_name, daily_cap, created_by)
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING id
            """,
            body.name, body.subject, body.body_html, body.from_name, body.daily_cap,
            getattr(caller, "email", None) or getattr(caller, "display_name", None) or "admin",
        )
    return {"id": str(row["id"])}


@router.get("/campaigns/{cid}")
async def get_campaign(cid: UUID, _c: AdminCaller = Depends(require_roles("super_admin"))) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        c = await conn.fetchrow("SELECT * FROM email_campaigns WHERE id = $1", cid)
        if not c:
            raise HTTPException(404, "Campaign not found")
        counts = await conn.fetchrow(
            """
            SELECT
              count(*)                                         AS total,
              count(*) FILTER (WHERE status='pending')         AS pending,
              count(*) FILTER (WHERE status='sent')            AS sent,
              count(*) FILTER (WHERE status='failed')          AS failed,
              count(*) FILTER (WHERE status='skipped')         AS skipped,
              count(*) FILTER (WHERE status='unsubscribed')    AS unsubscribed
            FROM email_recipients WHERE campaign_id = $1
            """,
            cid,
        )
        sample = await conn.fetch(
            """
            SELECT email, name, status, error, sent_at
            FROM   email_recipients WHERE campaign_id = $1
            ORDER  BY created_at DESC LIMIT 50
            """,
            cid,
        )
    return {
        "campaign": dict(c),
        "counts": dict(counts),
        "recipients_sample": [dict(r) for r in sample],
        "email_enabled": _email_enabled(),
    }


@router.patch("/campaigns/{cid}")
async def update_campaign(cid: UUID, body: CampaignIn, _c: AdminCaller = Depends(require_roles("super_admin"))) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        st = await conn.fetchval("SELECT status FROM email_campaigns WHERE id = $1", cid)
        if st is None:
            raise HTTPException(404, "Campaign not found")
        if st == "sending":
            raise HTTPException(409, "Pause the campaign before editing it")
        await conn.execute(
            """
            UPDATE email_campaigns
               SET name=$2, subject=$3, body_html=$4, from_name=$5, daily_cap=$6, updated_at=now()
             WHERE id=$1
            """,
            cid, body.name, body.subject, body.body_html, body.from_name, body.daily_cap,
        )
    return {"ok": True}


@router.delete("/campaigns/{cid}")
async def delete_campaign(cid: UUID, _c: AdminCaller = Depends(require_roles("super_admin"))) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM email_campaigns WHERE id = $1", cid)
    return {"ok": True}


# ── recipients ───────────────────────────────────────────────────────────────
class RecipientsIn(BaseModel):
    raw: str = Field(..., max_length=8_000_000)  # pasted CSV: "email,name" per line


@router.post("/campaigns/{cid}/recipients")
async def import_recipients(cid: UUID, body: RecipientsIn, _c: AdminCaller = Depends(require_roles("super_admin"))) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        if not await conn.fetchval("SELECT 1 FROM email_campaigns WHERE id = $1", cid):
            raise HTTPException(404, "Campaign not found")
        parsed, invalid, dups = _parse_recipients(body.raw)
        added = suppressed_skip = existing_skip = 0
        if parsed:
            emails = [e for e, _ in parsed]
            suppressed = {
                r["email"] for r in await conn.fetch(
                    "SELECT email FROM email_suppression WHERE email = ANY($1::text[])", emails
                )
            }
            existing = {
                r["email"] for r in await conn.fetch(
                    "SELECT email FROM email_recipients WHERE campaign_id=$1 AND email = ANY($2::text[])", cid, emails
                )
            }
            rows = []
            for email, name in parsed:
                if email in suppressed:
                    suppressed_skip += 1
                    continue
                if email in existing:
                    existing_skip += 1
                    continue
                rows.append((cid, email, name, secrets.token_hex(16)))
            if rows:
                await conn.executemany(
                    """INSERT INTO email_recipients (campaign_id, email, name, unsub_token)
                       VALUES ($1, $2, $3, $4) ON CONFLICT (campaign_id, email) DO NOTHING""",
                    rows,
                )
                added = len(rows)
        total_now = await conn.fetchval("SELECT count(*) FROM email_recipients WHERE campaign_id = $1", cid)
    return {
        "added": added,
        "duplicates": dups + existing_skip,
        "invalid": invalid,
        "suppressed": suppressed_skip,
        "total_now": int(total_now),
    }


# ── sending ──────────────────────────────────────────────────────────────────
@router.post("/campaigns/{cid}/start")
async def start_campaign(cid: UUID, _c: AdminCaller = Depends(require_roles("super_admin"))) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        st = await conn.fetchval("SELECT status FROM email_campaigns WHERE id = $1", cid)
        if st is None:
            raise HTTPException(404, "Campaign not found")
        pending = await conn.fetchval(
            "SELECT count(*) FROM email_recipients WHERE campaign_id=$1 AND status='pending'", cid
        )
        if pending == 0:
            raise HTTPException(400, "No pending recipients to send to")
        await conn.execute("UPDATE email_campaigns SET status='sending', updated_at=now() WHERE id=$1", cid)
    return {"ok": True, "status": "sending"}


@router.post("/campaigns/{cid}/pause")
async def pause_campaign(cid: UUID, _c: AdminCaller = Depends(require_roles("super_admin"))) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE email_campaigns SET status='paused', updated_at=now() WHERE id=$1 AND status='sending'", cid
        )
        st = await conn.fetchval("SELECT status FROM email_campaigns WHERE id=$1", cid)
    return {"ok": True, "status": st}


async def _progress(conn, cid: UUID, *, sent: int, failed: int, skipped: int, capped: bool) -> dict:
    row = await conn.fetchrow(
        "SELECT status, daily_cap, sent_today FROM email_campaigns WHERE id=$1", cid
    )
    remaining = await conn.fetchval(
        "SELECT count(*) FROM email_recipients WHERE campaign_id=$1 AND status='pending'", cid
    )
    return {
        "sent": sent, "failed": failed, "skipped": skipped,
        "remaining": int(remaining),
        "sent_today": int(row["sent_today"]), "daily_cap": int(row["daily_cap"]),
        "capped": capped, "status": row["status"], "email_enabled": _email_enabled(),
    }


@router.post("/campaigns/{cid}/send-batch")
async def send_batch(cid: UUID, _c: AdminCaller = Depends(require_roles("super_admin"))) -> dict:
    """Send up to BATCH_SIZE pending recipients, honouring the daily cap and the
    suppression list. The UI calls this in a loop while status == 'sending'."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        # Roll the daily counter over at midnight, then read the live state.
        row = await conn.fetchrow(
            """
            UPDATE email_campaigns
               SET sent_today = CASE WHEN sent_day IS DISTINCT FROM CURRENT_DATE THEN 0 ELSE sent_today END,
                   sent_day   = CURRENT_DATE
             WHERE id = $1
            RETURNING status, daily_cap, sent_today, from_name, subject, body_html
            """,
            cid,
        )
        if row is None:
            raise HTTPException(404, "Campaign not found")
        if row["status"] != "sending":
            return await _progress(conn, cid, sent=0, failed=0, skipped=0, capped=False)
        quota_left = max(0, int(row["daily_cap"]) - int(row["sent_today"]))
        if quota_left <= 0:
            return await _progress(conn, cid, sent=0, failed=0, skipped=0, capped=True)
        take = min(BATCH_SIZE, quota_left)
        recips = await conn.fetch(
            """
            SELECT id, email, name, unsub_token FROM email_recipients
             WHERE campaign_id=$1 AND status='pending'
             ORDER BY created_at LIMIT $2
            """,
            cid, take,
        )

    sent = failed = skipped = 0
    async with pool.acquire() as conn:
        for r in recips:
            # re-check status so a Pause mid-batch takes effect quickly
            still = await conn.fetchval("SELECT status FROM email_campaigns WHERE id=$1", cid)
            if still != "sending":
                break
            if await conn.fetchval("SELECT 1 FROM email_suppression WHERE email=$1", r["email"]):
                await conn.execute(
                    "UPDATE email_recipients SET status='skipped', error='suppressed' WHERE id=$1", r["id"]
                )
                skipped += 1
                continue
            unsub = f"{_base_url()}/api/marketing/unsubscribe?token={r['unsub_token']}"
            html = render_marketing_email(_merge(row["body_html"], r["name"], r["email"]), unsub)
            subject = _merge(row["subject"], r["name"], r["email"])
            ok, detail = await send_email_tracked(r["email"], subject, html, from_name=row["from_name"])
            if ok:
                await conn.execute(
                    "UPDATE email_recipients SET status='sent', sent_at=now(), error=NULL WHERE id=$1", r["id"]
                )
                sent += 1
            else:
                status = "skipped" if detail == "email_disabled" else "failed"
                await conn.execute(
                    "UPDATE email_recipients SET status=$2, error=$3 WHERE id=$1", r["id"], status, detail
                )
                if status == "failed":
                    failed += 1
                else:
                    skipped += 1
            await asyncio.sleep(INTER_SEND_DELAY)

        if sent:
            await conn.execute(
                "UPDATE email_campaigns SET sent_today = sent_today + $2, updated_at=now() WHERE id=$1", cid, sent
            )
        remaining = await conn.fetchval(
            "SELECT count(*) FROM email_recipients WHERE campaign_id=$1 AND status='pending'", cid
        )
        if remaining == 0:
            await conn.execute(
                "UPDATE email_campaigns SET status='done', updated_at=now() WHERE id=$1 AND status='sending'", cid
            )
        result = await _progress(conn, cid, sent=sent, failed=failed, skipped=skipped, capped=False)
    return result


class TestIn(BaseModel):
    email: EmailStr


@router.post("/campaigns/{cid}/test")
async def test_send(cid: UUID, body: TestIn, _c: AdminCaller = Depends(require_roles("super_admin"))) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        c = await conn.fetchrow("SELECT subject, body_html, from_name FROM email_campaigns WHERE id=$1", cid)
        if not c:
            raise HTTPException(404, "Campaign not found")
    unsub = f"{_base_url()}/api/marketing/unsubscribe?token=test-preview"
    html = render_marketing_email(_merge(c["body_html"], "there", str(body.email)), unsub)
    subject = "[TEST] " + _merge(c["subject"], "there", str(body.email))
    ok, detail = await send_email_tracked(str(body.email), subject, html, from_name=c["from_name"])
    if not ok:
        msg = "Email is not configured (set BREVO_API_KEY)" if detail == "email_disabled" else detail
        raise HTTPException(400, f"Test send failed: {msg}")
    return {"ok": True}


# ── suppression list ─────────────────────────────────────────────────────────
@router.get("/suppression")
async def list_suppression(_c: AdminCaller = Depends(require_roles("super_admin"))) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT email, reason, created_at FROM email_suppression ORDER BY created_at DESC LIMIT 500"
        )
        total = await conn.fetchval("SELECT count(*) FROM email_suppression")
    return {"suppression": [dict(r) for r in rows], "total": int(total)}


class SuppressIn(BaseModel):
    email: EmailStr


@router.post("/suppression")
async def add_suppression(body: SuppressIn, _c: AdminCaller = Depends(require_roles("super_admin"))) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO email_suppression (email, reason) VALUES ($1, 'manual') ON CONFLICT (email) DO NOTHING",
            str(body.email).lower(),
        )
    return {"ok": True}


@router.delete("/suppression/{email}")
async def remove_suppression(email: str, _c: AdminCaller = Depends(require_roles("super_admin"))) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM email_suppression WHERE email = $1", email.lower())
    return {"ok": True}


# ── public unsubscribe ───────────────────────────────────────────────────────
def _unsub_page(message: str) -> str:
    return (
        "<!doctype html><html><head><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        "<title>Unsubscribe — BotPlexus</title></head>"
        "<body style='font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:#f9fafb;"
        "display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0'>"
        "<div style='background:#fff;padding:40px;border-radius:12px;box-shadow:0 1px 3px rgba(0,0,0,.1);"
        "max-width:440px;text-align:center'>"
        "<h2 style='color:#4f46e5;margin:0 0 12px'>BotPlexus</h2>"
        f"<p style='color:#374151;font-size:15px;line-height:1.6;margin:0'>{message}</p>"
        "</div></body></html>"
    )


@public_router.get("/unsubscribe", response_class=HTMLResponse)
async def unsubscribe(token: str = Query(..., min_length=4, max_length=128)) -> HTMLResponse:
    pool = await get_pool()
    message = "You have been unsubscribed and will no longer receive these emails."
    async with pool.acquire() as conn:
        rec = await conn.fetchrow("SELECT email FROM email_recipients WHERE unsub_token = $1", token)
        if rec:
            async with conn.transaction():
                await conn.execute(
                    "UPDATE email_recipients SET status='unsubscribed' WHERE unsub_token=$1", token
                )
                await conn.execute(
                    "INSERT INTO email_suppression (email, reason) VALUES ($1, 'unsubscribed') "
                    "ON CONFLICT (email) DO NOTHING",
                    rec["email"].lower(),
                )
        else:
            message = "This unsubscribe link is invalid or has already been processed."
    return HTMLResponse(_unsub_page(message))
