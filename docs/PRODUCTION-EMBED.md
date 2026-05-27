# Production Embed — Code Changes & Deploy Checklist

**Date:** 2026-05-26
**Scope:** Code-side production hardening for cross-origin widget embed. Infrastructure setup (Cloud DNS / Cloud Run / Cloud Storage / Cloud CDN / Cloud Load Balancer) is **not** covered — your DevOps person owns that.

---

## What changed in code

### Backend

| File | Change |
|---|---|
| [`server/main.py`](../server/main.py) | New `WidgetCORSMiddleware` runs *before* the standard `CORSMiddleware`. On `/api/widget/*`, `/widget.v1.js`, `/widget-preview` it echoes the requesting Origin (so the embed works on any domain). On other paths it passes through to the standard CORS allowlist (so the dashboard stays locked down). Also handles OPTIONS preflight without invoking the route. |
| [`server/main.py`](../server/main.py) | `_widget_response()` now sets `Cross-Origin-Resource-Policy: cross-origin` on both 200 and 304 responses. Without this header, Chrome's CORB blocks the script when loaded from a CDN onto a third-party origin (with a generic, hard-to-debug error). |
| [`server/routes/embed_config.py`](../server/routes/embed_config.py) (new) | `GET /api/embed/config` — public endpoint returning `{api_base, widget_base, widget_script_url}`. The dashboard reads it to bake the right URLs into the embed snippet. Falls back to `request.base_url` when the env vars aren't set. |
| [`server/config.py`](../server/config.py) | New `widget_base_url` setting (env var `WIDGET_BASE_URL`). Empty → embed snippets use `PUBLIC_BASE_URL`. Set it when you split widget hosting onto a separate CDN domain. |
| [`server/routes/widget_public.py`](../server/routes/widget_public.py) | `POST /api/widget/handoff` now enforces the per-project `allowed_origins` allowlist (parity with `widget_query` / `widget_query_stream`). Before this, a malicious site could POST handoff rows to any project. |

### Frontend

| File | Change |
|---|---|
| [`client/src/pages/dashboard/embed.tsx`](../client/src/pages/dashboard/embed.tsx) | Fetches `/api/embed/config` on mount and uses `widget_script_url` from the response. Falls back to the dashboard's own origin when the backend doesn't respond (offline dev / pre-deploy). |

### Tests

| File | Change |
|---|---|
| [`server/tests/test_production_embed.py`](../server/tests/test_production_embed.py) (new) | 11 tests covering: widget-path CORS echoes Origin; dashboard CORS doesn't relax for third-party origins; `/api/embed/config` returns sensible defaults + honors override; `widget.v1.js` carries CORP on both 200 and 304; `widget_handoff` enforces allowed_origins. |
| [`server/tests/test_handoff_plan_gate.py`](../server/tests/test_handoff_plan_gate.py) | Owner row mocks updated to include `allowed_origins: []` (empty = allow-anywhere, preserves prior test semantics). |

**Full suite: 489 passed, 0 failed.**

---

## What you have to do in GCP

You said greenfield. Recommended subdomain split:

```
app.botgpt.com    → dashboard SPA   (Firebase Hosting OR Cloud Run for the React build)
api.botgpt.com    → backend API     (Cloud Run — already containerised, see Dockerfile)
widget.botgpt.com → widget.v1.js    (Cloud Storage + Cloud CDN)
```

### 1. DNS (Cloud DNS)

Create A or CNAME records on `botgpt.com` pointing each subdomain at the right GCP service. Low TTL (60s) during setup; raise to 3600s once stable.

### 2. SSL

Use Google-managed SSL on Cloud Load Balancer — auto-provisioned, auto-renewed, no manual expiry.

### 3. Backend on Cloud Run

The existing `Dockerfile` is already production-ready (non-root UID 10001, healthcheck, multi-stage build). Cloud Run settings:

- **Min instances: 2** — eliminates cold starts on chat endpoint.
- **Request timeout: 60s** — LLM responses can be slow.
- **Concurrency per instance: 80** (Cloud Run default) — tune via load test.
- **Ingress: all** — public internet traffic.
- **Custom domain mapping**: `api.botgpt.com` → this Cloud Run service.

**Env vars to set** (all via Secret Manager, not Cloud Run env config UI):

```bash
ENVIRONMENT=production
DATABASE_URL=<neon connection string>
OPENAI_API_KEY=<key>
SUPABASE_JWT_SECRET=<long random>
REQUIRE_ASYMMETRIC_JWT=true
ENFORCE_HTTPS=true
ALLOW_DEBUG_ENDPOINTS=false
MOCK_BILLING=false
CORS_ORIGINS=https://app.botgpt.com         # DASHBOARD ONLY — widget surfaces handled by middleware
PUBLIC_BASE_URL=https://api.botgpt.com
WIDGET_BASE_URL=https://widget.botgpt.com   # OMIT this when serving widget.v1.js from same domain as API
STORAGE_BACKEND=s3                          # gcs not currently supported; use a GCS-S3-compat shim
TRUSTED_PROXIES=                            # empty = trust all (default behind a single Cloud LB)
# … see .env.example for the full list
```

**Important:** `CORS_ORIGINS` only governs the dashboard surface. **Do not** add customer domains here — the `WidgetCORSMiddleware` handles widget paths separately and accepts any origin.

### 4. Widget script on Cloud Storage + Cloud CDN

The repo ships `server/static/widget.js` and the backend serves it at `/widget.v1.js`. For production with CDN:

```bash
# Build once locally or in CI
cp server/static/widget.js widget.v1.js

# Upload to bucket with the right headers
gcloud storage cp widget.v1.js gs://botgpt-widget-prod/widget.v1.js \
  --content-type=application/javascript \
  --cache-control="public, max-age=31536000, immutable" \
  --custom-metadata="cross-origin-resource-policy=cross-origin"

# Make publicly readable
gcloud storage objects update gs://botgpt-widget-prod/widget.v1.js --add-acl-grant=entity=AllUsers,role=READER
```

Then put **Cloud CDN** in front of the bucket and map `widget.botgpt.com` to it. Cloud CDN respects the `Cache-Control: immutable` and serves from edge POPs worldwide.

**Versioning:** when you change widget.js, upload it under a NEW versioned name (`widget.v1.2.0.js`) and update `widget_script_url` to point at it — the `immutable` cache directive means old URLs stay forever-cached. Don't overwrite the old file; that defeats the cache.

### 5. CORP header on the GCS bucket

Cloud Storage doesn't have a built-in way to set custom headers per-object via console. Either:

- Use `gsutil setmeta -h "Cross-Origin-Resource-Policy:cross-origin"` on every upload, OR
- Put Cloud CDN in front with a **response header policy** that injects `Cross-Origin-Resource-Policy: cross-origin` on widget.v1.js responses.

Without this header, Chrome's CORB blocks the script. (When the backend serves widget.v1.js directly via Cloud Run, the code in `server/main.py:_widget_response` already sets the header — no extra config.)

### 6. Cloud Load Balancer routes

```
api.botgpt.com/*    → Cloud Run service "botgpt-api"
app.botgpt.com/*    → Firebase Hosting / Cloud Run service "botgpt-dashboard"
widget.botgpt.com/* → GCS backend bucket "botgpt-widget-prod"
```

Cloud Armor in front with a baseline ruleset: rate limit per IP, OWASP CRS. Keep the chat endpoints relatively permissive — the app already has per-IP rate limiting in code ([`server/middleware/rate_limit.py`](../server/middleware/rate_limit.py)).

### 7. Secret Manager

All API keys (OpenAI, Anthropic, Razorpay/Stripe, Supabase JWT, Resend) live in Secret Manager. Cloud Run service account needs the `Secret Manager Secret Accessor` IAM role. Reference them in the service definition as `--set-secrets=OPENAI_API_KEY=openai-api-key:latest`.

The codebase already refuses to boot when production-mode secrets contain placeholder values — see `validate_production_config()` in [`server/config.py`](../server/config.py).

---

## How the embed snippet works in production

After deploy, a customer in the dashboard sees a snippet like:

```html
<script
  src="https://widget.botgpt.com/widget.v1.js"
  data-project-id="abc-123-…"
  data-api-base="https://api.botgpt.com"
></script>
```

Flow at runtime:
1. Customer's page on `shop.customer.com` loads the script from `widget.botgpt.com` (Cloud CDN, cached at edge).
2. Script reads `data-api-base` and fires `GET https://api.botgpt.com/api/widget/config?project_id=...`.
3. Browser sends `Origin: https://shop.customer.com`. `WidgetCORSMiddleware` echoes it back.
4. Per-project `allowed_origins` is checked in route code (`widget_public.py`) — if `shop.customer.com` is in the project's allowlist (or list is empty = allow-anywhere), the response goes through.
5. Visitor opens the chat. `POST /api/widget/query/stream` runs the same Origin check + the standard auth + quota gates.

Empty `allowed_origins` = back-compat allow-anywhere. The customer should add specific domains in the embed settings page once they go live.

---

## Validation checklist for after deploy

Run these against the live production URLs:

```bash
# 1. CDN serves widget.v1.js with CORP
curl -I https://widget.botgpt.com/widget.v1.js \
  | grep -i cross-origin-resource-policy
# Expected: cross-origin

# 2. Embed config returns production URLs
curl -s https://api.botgpt.com/api/embed/config
# Expected: {"api_base":"https://api.botgpt.com","widget_base":"https://widget.botgpt.com",
#            "widget_script_url":"https://widget.botgpt.com/widget.v1.js"}

# 3. Widget CORS preflight from a customer origin
curl -X OPTIONS -H "Origin: https://shop.customer.com" \
     -H "Access-Control-Request-Method: POST" \
     -i https://api.botgpt.com/api/widget/config?project_id=<UUID>
# Expected: HTTP 204, Access-Control-Allow-Origin: https://shop.customer.com,
#           Vary: Origin

# 4. Dashboard CORS rejects unknown origins
curl -X OPTIONS -H "Origin: https://shop.customer.com" \
     -H "Access-Control-Request-Method: GET" \
     -i https://api.botgpt.com/api/projects
# Expected: NO Access-Control-Allow-Origin header echoing shop.customer.com
#           (the standard CORSMiddleware silently rejects)

# 5. End-to-end embed on a real third-party page
# Create a plain HTML file on any host (e.g. https://glitch.com), paste the
# snippet from your dashboard's Embed tab, open in a browser, send a message.
# Network tab should show:
#   widget.v1.js  → 200, application/javascript, CORP: cross-origin
#   /api/widget/config?project_id=…  → 200 with echoed Allow-Origin
#   /api/widget/query/stream  → 200 (or 200-streaming)
```

---

## Known limitations

- **No Shadow DOM yet** — widget styles are scoped to `#botgpt-root` via CSS specificity. Most host sites are fine; aggressive global resets can still leak in. A Shadow DOM refactor would isolate completely but adds ~5KB and breaks the `custom_css` sanitiser flow. Defer until a customer reports breakage.
- **Single CDN region** — Cloud CDN is globally cached, but the API stays in one region. For non-India users hitting Mumbai, expect 200–400ms RTT on the first chat token. Consider multi-region Cloud Run if you onboard a US/EU-heavy customer base.
- **No CDN cache for `/api/embed/config`** — currently uncached because it varies by deploy. Adding a `Cache-Control: public, max-age=300` on the response would let CDN cache it for 5 minutes and shave the first-paint latency on the embed page. Easy win when ready.

---

## Files changed

```
Backend:
  server/main.py                          MOD   WidgetCORSMiddleware + CORP header
  server/config.py                        MOD   widget_base_url setting
  server/routes/embed_config.py           NEW   GET /api/embed/config
  server/routes/widget_public.py          MOD   widget_handoff allowed_origins gate

Frontend:
  client/src/pages/dashboard/embed.tsx    MOD   reads /api/embed/config for snippet URLs

Tests:
  server/tests/test_production_embed.py   NEW   11 cross-origin embed tests
  server/tests/test_handoff_plan_gate.py  MOD   added allowed_origins: [] to mocks

Docs:
  docs/PRODUCTION-EMBED.md                NEW   this file
```

No DB migrations required.
