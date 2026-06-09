"""
Transactional email via Resend (https://resend.com).

Uses the Resend REST API directly via httpx — no extra SDK required.
Set RESEND_API_KEY and FROM_EMAIL in .env to enable delivery.
When RESEND_API_KEY is unset, send_email logs a warning and returns silently.

Fire-and-forget pattern (inside any async handler):
    import asyncio
    from server.email import send_email, render_team_invite
    subject, html = render_team_invite(...)
    asyncio.create_task(send_email(to, subject, html))
"""
from __future__ import annotations

import logging

import httpx

logger = logging.getLogger(__name__)

_RESEND_API = "https://api.resend.com/emails"
_BREVO_API = "https://api.brevo.com/v3/smtp/email"


def _split_from(from_addr: str, override_name: str | None = None) -> tuple[str, str]:
    """Split ``'Name <addr@domain>'`` into ``(display_name, email)``."""
    import re

    m = re.search(r"<([^>]+)>", from_addr)
    email = (m.group(1) if m else from_addr).strip()
    name = override_name or (from_addr.split("<")[0].strip() or "BotPlexus")
    return name, email


async def _deliver(
    to: str, subject: str, html_body: str, from_name: str | None = None
) -> tuple[bool, str]:
    """Send one email via the configured provider; return ``(ok, detail)``.

    Prefers Brevo (``BREVO_API_KEY``) and falls back to Resend
    (``RESEND_API_KEY``). Returns ``(False, "email_disabled")`` when neither is
    configured. Never raises — callers decide how to surface the result.
    """
    from server.config import get_settings

    s = get_settings()
    brevo = (s.brevo_api_key or "").strip()
    resend = (s.resend_api_key or "").strip()
    name, email_addr = _split_from(
        (s.from_email or "BotPlexus <noreply@botplexus.com>").strip(), from_name
    )
    if not brevo and not resend:
        return (False, "email_disabled")

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            if brevo:
                resp = await client.post(
                    _BREVO_API,
                    headers={
                        "api-key": brevo,
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                    },
                    json={
                        "sender": {"email": email_addr, "name": name},
                        "to": [{"email": to}],
                        "subject": subject,
                        "htmlContent": html_body,
                    },
                )
                if resp.status_code in (200, 201):
                    return (True, str(resp.json().get("messageId", "")))
                return (False, f"brevo_http_{resp.status_code}: {resp.text[:160]}")

            resp = await client.post(
                _RESEND_API,
                headers={"Authorization": f"Bearer {resend}", "Content-Type": "application/json"},
                json={"from": f"{name} <{email_addr}>", "to": [to], "subject": subject, "html": html_body},
            )
            if resp.status_code in (200, 201):
                return (True, str(resp.json().get("id", "")))
            return (False, f"resend_http_{resp.status_code}: {resp.text[:160]}")
    except Exception as exc:  # noqa: BLE001
        return (False, str(exc)[:160])


async def send_email(to: str, subject: str, html_body: str) -> None:
    """Fire-and-forget transactional email. Logs on failure; never raises."""
    ok, detail = await _deliver(to, subject, html_body)
    if ok:
        logger.info("email sent: id=%s to=%s subject=%r", detail, to, subject)
    elif detail == "email_disabled":
        logger.warning("email skipped — no email provider configured (to=%s subject=%r)", to, subject)
    else:
        logger.error("email send failed: to=%s subject=%r detail=%s", to, subject, detail)


async def send_email_tracked(
    to: str, subject: str, html_body: str, from_name: str | None = None
) -> tuple[bool, str]:
    """Send one email and report the outcome.

    Returns ``(ok, detail)`` where ``detail`` is the provider message id on
    success, ``"email_disabled"`` when no provider is configured (so campaign
    senders mark the recipient skipped, not failed), or a short error string.
    """
    return await _deliver(to, subject, html_body, from_name=from_name)


# ── HTML helpers ───────────────────────────────────────────────────────────────

_BTN = (
    "display:inline-block;padding:12px 24px;background:#4f46e5;color:#ffffff;"
    "text-decoration:none;border-radius:6px;font-weight:600;font-size:15px;"
)
_MUTED = "font-size:13px;color:#6b7280;"
_BODY_FONT = (
    "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,"
    "Arial,sans-serif;font-size:15px;line-height:1.6;color:#1a1a1a;"
)


def _esc(text: str) -> str:
    """Minimal HTML-escape for safe template interpolation."""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _wrap(inner: str) -> str:
    """Wrap email body in a consistent shell layout."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
</head>
<body style="margin:0;padding:0;background:#f9fafb;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#f9fafb;padding:40px 20px;">
    <tr><td align="center">
      <table width="560" cellpadding="0" cellspacing="0"
             style="background:#ffffff;border-radius:8px;overflow:hidden;
                    box-shadow:0 1px 3px rgba(0,0,0,.1);">
        <tr>
          <td style="background:#4f46e5;padding:20px 32px;">
            <span style="font-family:sans-serif;font-size:20px;font-weight:700;color:#fff;">
              BotPlexus
            </span>
          </td>
        </tr>
        <tr>
          <td style="{_BODY_FONT}padding:32px;">
            {inner}
          </td>
        </tr>
        <tr>
          <td style="{_MUTED}padding:16px 32px 32px;border-top:1px solid #f3f4f6;">
            This email was sent by BotPlexus. If you have questions, reply to this email.
          </td>
        </tr>
      </table>
    </td></tr>
  </table>
</body>
</html>"""


def render_marketing_email(body_html: str, unsubscribe_url: str) -> str:
    """Wrap an admin-authored campaign body in the BotPlexus shell plus a
    compliant footer with a working unsubscribe link. ``body_html`` should already
    have merge fields ({{name}}, {{email}}) substituted in."""
    footer = (
        f'<p style="{_MUTED}margin:28px 0 0;border-top:1px solid #f3f4f6;padding-top:16px;">'
        f'You are receiving this email from BotPlexus. '
        f'<a href="{unsubscribe_url}" style="color:#6b7280;text-decoration:underline;">'
        f'Unsubscribe</a> to stop receiving these.'
        f'</p>'
    )
    return _wrap(body_html + footer)


# ── Templates ──────────────────────────────────────────────────────────────────

def render_team_invite(
    inviter_email: str,
    project_name: str,
    role: str,
    invite_url: str,
) -> tuple[str, str]:
    """Return (subject, html) for a team-invitation email."""
    subject = f"You've been invited to join {project_name} on BotPlexus"
    inner = f"""
<h2 style="margin:0 0 16px;font-size:22px;font-weight:700;">You have a team invitation</h2>
<p style="margin:0 0 16px;">
  <strong>{_esc(inviter_email)}</strong> has invited you to collaborate on
  <strong>{_esc(project_name)}</strong> as <strong>{_esc(role)}</strong>.
</p>
<p style="margin:0 0 28px;">Click the button below to accept and get started.</p>
<p style="margin:0 0 32px;">
  <a href="{invite_url}" style="{_BTN}">Accept Invitation</a>
</p>
<p style="{_MUTED}margin:0;">
  If you weren&rsquo;t expecting this invitation you can safely ignore this email.
  This link expires in 7&nbsp;days.
</p>"""
    return subject, _wrap(inner)


def render_handoff_notification(
    project_name: str,
    user_message: str,
    dashboard_url: str,
) -> tuple[str, str]:
    """Return (subject, html) for a human-handoff notification email."""
    subject = f"[BotPlexus] Human handoff requested — {project_name}"
    preview = _esc((user_message or "").strip()[:400]) or "No message provided."
    inner = f"""
<h2 style="margin:0 0 16px;font-size:22px;font-weight:700;">Human handoff requested</h2>
<p style="margin:0 0 16px;">
  A visitor on your <strong>{_esc(project_name)}</strong> chatbot is requesting
  to speak with a human agent.
</p>
<table width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 28px;">
  <tr>
    <td style="background:#f3f4f6;border-radius:6px;padding:16px;">
      <p style="margin:0 0 6px;font-size:12px;font-weight:600;color:#6b7280;
                text-transform:uppercase;letter-spacing:.05em;">Visitor message</p>
      <p style="margin:0;">{preview}</p>
    </td>
  </tr>
</table>
<p style="margin:0 0 32px;">
  <a href="{dashboard_url}" style="{_BTN}">View in Dashboard</a>
</p>
<p style="{_MUTED}margin:0;">
  Log in to your BotPlexus dashboard to respond and mark the request resolved.
</p>"""
    return subject, _wrap(inner)


def render_lead_notification(
    project_name: str,
    lead: dict,
    dashboard_url: str,
) -> tuple[str, str]:
    """Return (subject, html) for a new-lead notification email."""
    subject = f"[BotPlexus] New lead captured — {project_name}"

    field_rows = ""
    for key, label in [
        ("name",    "Name"),
        ("email",   "Email"),
        ("phone",   "Phone"),
        ("company", "Company"),
        ("intent",  "Intent"),
    ]:
        val = (lead.get(key) or "").strip()
        if val:
            field_rows += f"""
      <tr>
        <td style="padding:8px 12px;font-size:13px;font-weight:600;color:#6b7280;
                   white-space:nowrap;width:90px;border-bottom:1px solid #f3f4f6;">
          {label}
        </td>
        <td style="padding:8px 12px;border-bottom:1px solid #f3f4f6;">{_esc(val)}</td>
      </tr>"""

    inner = f"""
<h2 style="margin:0 0 16px;font-size:22px;font-weight:700;">New lead captured</h2>
<p style="margin:0 0 20px;">
  A new lead was captured on your <strong>{_esc(project_name)}</strong> chatbot.
</p>
<table width="100%" cellpadding="0" cellspacing="0"
       style="margin:0 0 28px;border:1px solid #e5e7eb;border-radius:6px;overflow:hidden;">
  <tbody>{field_rows}
  </tbody>
</table>
<p style="margin:0 0 32px;">
  <a href="{dashboard_url}" style="{_BTN}">View All Leads</a>
</p>
<p style="{_MUTED}margin:0;">
  Manage and export your leads from the Leads section of your BotPlexus dashboard.
</p>"""
    return subject, _wrap(inner)
