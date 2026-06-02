# BotPlexus — Security Posture

A summary of the security controls that ship in this repo and a contact for
responsible disclosure.

## Reporting a vulnerability

Email **security@yourdomain.com** (replace with your real address before
publishing). Please do not file public issues for security bugs. We aim to
acknowledge within one business day and ship a fix within 30 days for
high/critical issues.

## What is protected

| Area | Control | Where |
|------|---------|-------|
| Authentication | Supabase JWT (ES256 via JWKS; HS256 refused in prod when `REQUIRE_ASYMMETRIC_JWT=true`) | `server/auth.py` |
| Authorisation | RBAC via `check_project_permission` on every tenant-scoped endpoint | `server/permissions.py`, every route module |
| API keys | SHA-256 hashed at rest; rate-limited per-key based on plan | `server/auth.py`, `server/routes/api_keys.py` |
| Identity JWT (widget) | HS256, required `iat`/`exp`, max 15-minute lifetime | `server/routes/widget_public.py:_verify_identity_jwt` |
| SSRF | Centralised `safe_http.SafeAsyncClient` validates every outbound URL (RFC1918 / loopback / cloud metadata blocked) and re-validates every redirect hop. Body size capped per call. | `server/tools/safe_http.py`, `server/tools/url_guard.py` |
| Webhook receivers | HMAC-SHA256 signature REQUIRED — `webhook_secret` must be configured | `server/routes/webhook_receiver.py` |
| CORS | Explicit allowlist required in production; `*` and empty refused at startup | `server/main.py`, `server/config.validate_production_config` |
| CSP / headers | Strict CSP with `object-src 'none'`, `frame-ancestors 'none'` (except widget paths), HSTS, COOP, CORP, X-Content-Type-Options | `server/main.py:SecurityHeadersMiddleware` |
| CSS sanitisation | tinycss2-based; drops `url()`, `image-set()`, `expression()`, `javascript:`, `vbscript:`, `data:`, `-moz-binding`, `behavior:` | `server/css_sanitizer.py` |
| XSS in widget | All untrusted strings rendered via `createElement` + `textContent`; custom CSS additionally scoped to `#botgpt-root` | `server/static/widget.js` |
| Rate limiting | Per-IP sliding window (Redis-backed, in-memory fallback) on `/api/query`, `/api/chat`, and every `/api/widget/*` path | `server/middleware/rate_limit.py` |
| File uploads | Size cap, MIME sniff via libmagic, zip-bomb defence for docx/xlsx, extension allowlist | `server/routes/documents.py` |
| Secrets at rest | `server/crypto/secrets.py` AES encrypts workspace_secrets with `BOTGPT_SECRETS_KEY` | `server/crypto/`, `server/routes/secrets.py` |
| PII | `detect_pii` / `mask_pii` applied in widget path; configurable `pii_mode = off / mask / block` | `server/pii.py`, `server/routes/widget_public.py` |
| Content moderation | OpenAI Moderation API call before pipeline; configurable severity threshold | `server/moderation.py` |
| Audit | `audit_log` table with retention; fire-and-forget supervised writes | `server/audit.py` |
| Dependency hygiene | python-jose >=3.4.0 (CVE-2024-33663), httpx >=0.27.2, deps reviewed quarterly | `requirements.txt` |
| Production config | Startup validator refuses to boot if `.env` contains placeholders, `MOCK_BILLING=true`, `CORS_ORIGINS=*`, `STORAGE_BACKEND=local`, or `ALLOW_DEBUG_ENDPOINTS=true` | `server/config.validate_production_config` |
| GDPR Article 17 | `DELETE /api/projects/{id}/customers/{cid}` cascades through all PII tables | `server/routes/customers.py` |
| GDPR Article 20 | `GET /api/projects/{id}/customers/{cid}/export` returns the full JSON record | `server/routes/customers.py` |
| Retention | Hourly worker auto-purges `chat_messages`, `tool_executions`, `tool_egress_log`, `agentic_turns`, `audit_log` past per-project horizon | `server/retention.py` |
| Spend cap | Per-tenant `projects.monthly_usd_budget` checked at the start of every agentic turn | `server/usage.py:check_monthly_usd_budget` |

## What is NOT yet protected

These are tracked follow-ups; they did not block the V1 ship gate.

- **RLS engagement is partial.** Migration 014 adds policies to every PII
  table. The `customers` routes are fully migrated to
  `acquire_for_project()`. The remaining ~30 tenant-scoped routes (see
  `docs/RLS-MIGRATION.md`) still use `pool.acquire()` and so do not yet
  engage RLS. The bypass-when-unset clause keeps them functional; the
  follow-up sprint converts them and then drops the bypass.
- **Widget SSE auto-reconnect.** Users see "Something went wrong" on
  transient network loss; manual refresh is required.
- **Distributed circuit breaker state.** State is process-local; with N
  workers the trip threshold becomes 5×N. Move to Redis to fix.
- **OAuth refresh hardening for channel integrations.** State / PKCE
  audits incomplete for Discord and WhatsApp.

## Out of scope

- HIPAA. The service is not HIPAA-eligible. Do not configure customers with
  PHI without a BAA from every sub-processor and a separate compliance pass.
- PCI-DSS. We do not handle card data. Stripe is the PCI surface.

## Coordinated disclosure timeline

1. T+0: We acknowledge receipt.
2. T+5d: We confirm impact and severity.
3. T+30d: We aim to have a fix deployed for high/critical.
4. T+90d: We aim to publish a CVE / advisory unless extended jointly.
