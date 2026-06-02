# Building Agentic Bots

## What is an Agentic Bot?

An Agentic Bot uses GPT-4o with function-calling to take real actions on your behalf — querying APIs, looking up orders, booking refunds, or automating multi-step workflows. Unlike a FAQ Bot (which searches your uploaded documents and returns text answers), an Agentic Bot can call external HTTP endpoints, chain multiple tool calls in a single turn, and pause mid-turn to ask the user for confirmation before executing sensitive actions.

---

## Getting Started

1. **Create a project** — open the dashboard, click **New project**, and select **Agentic Bot**.
2. **Plan requirement** — Agentic Bots require the **Pro plan or higher**. Free and Starter plans cannot create agentic projects.
3. After creation, the sidebar shows an **Agent** menu item instead of "Train" and "Knowledge Gaps".
4. Navigate to **Agent → Tools** to register your first tool.

---

## Registering Tools

Tools are HTTP endpoints (or built-in actions) the agent can call. Register them under **Agent → Tools**.

### HTTP tool

| Field | Description |
|-------|-------------|
| **Name** | Snake-case identifier used in the model prompt (`get_order_status`) |
| **Kind** | `http` for a single endpoint, `openapi` for a whole spec |
| **Spec** | JSON object with `method`, `url_template`, and optional `auth_ref` |
| **Input Schema** | JSON Schema describing the arguments the model must supply |
| **Requires confirmation** | If checked, the agent pauses and shows a confirmation card before executing |

Example spec for an HTTP tool:

```json
{
  "method": "GET",
  "url_template": "https://api.example.com/orders/{{order_id}}",
  "auth_ref": "EXAMPLE_API_KEY"
}
```

### OpenAPI import

Click **Import OpenAPI** and provide a URL or paste raw YAML. BotPlexus parses every operation and creates one tool per endpoint automatically.

### Built-in tools

Two built-in tools are always available to every agentic bot:

| Tool | Description |
|------|-------------|
| `rag_search` | Searches the project knowledge base — lets the agent answer doc-based questions without a registered tool |
| `escalate_to_human` | Triggers a human-handoff event; use it in fallback scenarios |

---

## Secrets

Secrets are encrypted API keys and tokens the agent can inject into HTTP headers or URL templates at runtime. They are **never** returned in API responses.

**Adding a secret:**

1. Go to **Agent → Secrets** and click **Add Secret**.
2. Enter a name (alphanumeric, dashes, underscores — e.g. `SHOPIFY_API_KEY`) and the plaintext value.
3. Reference it in tool specs using `{{secrets.SHOPIFY_API_KEY}}`.

BotPlexus substitutes the decrypted value at execution time; the plaintext is never logged or stored anywhere except the encrypted column.

---

## Testing Tools

Use the **Test** button (▶) next to any tool in the **Tools** tab to dry-run it with custom arguments. Test executions:

- Are rate-limited to **10 calls per project per minute**.
- Do **not** write a row to the tool execution log.
- Return the full HTTP response body so you can validate your spec before going live.

---

## Confirmations

When a tool has **Requires confirmation** enabled, the agent pauses before calling it and emits a `confirm_required` SSE event. The widget can render a confirmation card (approve / deny) and re-submit the request with `pending_turn_id` and `approved: true|false`.

- Approved → the tool executes and the turn continues.
- Denied → the agent is told the action was declined and can offer an alternative.
- Unanswered for **10 minutes** → the pending turn expires and the user must re-send their message.

---

## Quota & Limits

| Plan | Max tools / project | Monthly tool calls |
|------|--------------------|--------------------|
| Free / Starter | — (agentic not available) | — |
| **Pro** | 10 | **5,000** |
| **Business** | 50 | **50,000** |
| Scale / Enterprise | 50 | 50,000 |

Quotas are counted per subscription (across all agentic projects). The quota resets on your billing date (or the 1st of each calendar month for annual plans).

When **90 %+** of the quota is used, the Agent Studio shows an amber warning banner.  
When **100 %** is reached, the widget returns HTTP **402** and tool calls are blocked until the quota resets. Upgrade your plan for a higher limit.

---

## Fallback Behavior

If a tool fails or the maximum iteration limit (6 turns) is reached, the agent:

1. Feeds the error back to the model for one retry attempt.
2. On a second consecutive failure, creates a **human-handoff** event and returns a fallback message ("I wasn't able to complete that request. Would you like me to connect you with a human agent?").
3. If the agentic quota is hit, the widget returns a 402 error immediately — no fallback RAG query is attempted.

---

## Examples

### 1. Embedding the widget and observing SSE events

```bash
curl -N -X POST https://your-app.com/api/widget/stream \
  -H "Content-Type: application/json" \
  -d '{
    "project_id": "YOUR_PROJECT_UUID",
    "question": "What is the status of order #12345?"
  }'
```

**Response stream (Server-Sent Events):**

```
data: {"type":"tool_call","tool_call_id":"call_abc","name":"get_order_status","arguments":{"order_id":"12345"}}

data: {"type":"tool_result","name":"get_order_status","status":"ok","latency_ms":312}

data: {"type":"token","content":"Your order #12345 is "}
data: {"type":"token","content":"out for delivery."}

data: {"type":"done","answer":"Your order #12345 is out for delivery.","sources":[]}
```

### 2. Approving a confirmation

When a tool has `requires_confirmation: true`, the stream emits:

```
data: {"type":"confirm_required","name":"issue_refund","arguments":{"order_id":"12345","amount":29.99},"pending_turn_id":"UUID"}
```

Re-submit with approval:

```bash
curl -N -X POST https://your-app.com/api/widget/stream \
  -H "Content-Type: application/json" \
  -d '{
    "project_id": "YOUR_PROJECT_UUID",
    "pending_turn_id": "UUID",
    "approved": true
  }'
```

### 3. Handling a quota error (HTTP 402)

```javascript
const res = await fetch("/api/widget/stream", { method: "POST", body: JSON.stringify({...}) });
if (res.status === 402) {
  const err = await res.json();
  console.error(err.detail);
  // "Agentic call quota exceeded for this billing period"
  // err.limit, err.used, err.upgrade_url are also available
}
```

---

---

## Destructive Tools and Idempotency

Some tools mutate external state — issuing a refund, cancelling an order, sending an email. If the upstream endpoint returns a transient 5xx after the action already succeeded, the agent loop will retry and could execute the action **twice**.

### Marking a tool as destructive

Check **"This tool makes changes (destructive)"** in the tool editor. This:

1. Automatically enables **Requires confirmation** (users see a confirmation card before the first execution).
2. Instructs the executor to inject an `Idempotency-Key` header on every HTTP request.

### How the Idempotency-Key is computed

```
Idempotency-Key: sha256(conversation_id + tool_call_id)
```

`tool_call_id` is the unique function-call identifier assigned by OpenAI for that specific invocation. Because the same ID is reused on every retry of the same call, the upstream service sees an identical key and can safely deduplicate the request.

### What your server MUST do

Your endpoint **must** honour the `Idempotency-Key` header by:

1. Storing the key alongside the operation result (e.g. in a `idempotency_keys` table).
2. On a second request with the same key, returning the **original response** without re-executing.

This is identical to the pattern required by [Stripe's idempotency keys](https://docs.stripe.com/api/idempotent_requests). Stripe's documentation is the canonical reference for implementing server-side idempotency correctly.

> **Important:** BotPlexus injects the header but cannot enforce that your server honours it. If your endpoint ignores `Idempotency-Key`, destructive actions may still execute more than once on retry.

---

## Egress Log (Outbound Call Audit)

Every HTTP call the tool executor makes is written to an append-only `tool_egress_log` table.
This log is the system-of-record for outbound data-egress and can be used to respond to
"did your bot contact a third party?" inquiries without relying on LLM transcripts.

### What is stored

| Column | Value |
|--------|-------|
| `method` | HTTP verb (GET, POST, …) |
| `url_hostname` | Host + port (e.g. `api.example.com`) |
| `url_path` | Path only — **no query string** — so secrets in query params are never logged |
| `status` | `ok` / `error` / `timeout` / `denied` |
| `bytes_sent` | Size of the JSON request body in bytes (0 for GET) |
| `bytes_received` | Bytes read from the response stream |
| `turn_id` | Links the call to the parent agentic turn (NULL for /test endpoint calls) |

Request bodies, response bodies, and HTTP headers are intentionally **not** stored here.
Full request and response details appear in `tool_executions` for debugging.

### What is NOT stored

- Query string parameters (to prevent accidental logging of API keys in query params)
- Request or response body content
- Authorization headers or any other header values

### Append-only guarantee

Rows are only ever inserted, never updated or deleted. The application has no `DELETE`
or `UPDATE` path to this table. Retention is governed by your database-level backup policy.

### Viewing the log

Open **Agent → Compliance** (collapsed section at the bottom of the Agent Studio page).
You can filter by hostname and page through results. The API endpoint is:

```
GET /api/projects/{project_id}/egress-log?page=1&limit=50&hostname=api.example.com
```

Access requires **owner or admin** role on the project.

### Scope

Every outbound HTTP call is logged regardless of outcome:

- Successful calls (`ok`)
- HTTP error responses (`error`)
- Network timeouts (`timeout`)
- Calls blocked by the SSRF allowlist (`denied`)

Calls that are suppressed before any network activity (schema validation failure,
circuit-breaker open, `test_mode` dry-run) do **not** appear in the egress log
because no packet left the host.

---

## Connecting Internal APIs

BotPlexus's tool executor makes outbound HTTPS calls from its cloud host to your tool URLs.  
If your business API runs inside a private network (local dev machine, VPC, on-prem server), it is not directly reachable from the internet. Use one of the following patterns to expose it securely.

---

### Option A — Cloudflare Tunnel (recommended for production)

Cloudflare Tunnel creates an encrypted outbound tunnel from your server to Cloudflare's edge. No inbound firewall rules or port forwarding needed.

```bash
# 1. Install cloudflared
brew install cloudflare/cloudflare/cloudflared   # macOS
# or: https://developers.cloudflare.com/cloudflare-one/connections/connect-apps/install-and-setup/

# 2. Authenticate (one time)
cloudflared tunnel login

# 3. Create a named tunnel
cloudflared tunnel create my-api-tunnel

# 4. Start the tunnel — forwards public HTTPS to localhost:8080
cloudflared tunnel run --url http://localhost:8080 my-api-tunnel
```

Your API is now reachable at `https://my-api-tunnel.<your-account>.cfargotunnel.com`.  
Use that URL as the `url_template` in your BotPlexus tool spec.

**Advantages:** Custom domain, persistent URL, free tier available, mTLS optional.

---

### Option B — ngrok (fastest for local dev / testing)

ngrok gives you a temporary public URL in seconds — no account needed for the basic tunnel.

```bash
# Install
brew install ngrok   # or download from https://ngrok.com/download

# Expose localhost:8080
ngrok http 8080
```

Copy the `https://xxxx.ngrok-free.app` URL shown in the output and paste it into your tool spec.

> **Note:** The URL changes every time ngrok restarts unless you have a paid ngrok account with a reserved domain. Use Cloudflare Tunnel or AWS API Gateway for stable production URLs.

---

### Option C — AWS API Gateway (production VPC integration)

If your API runs in an AWS VPC, use API Gateway with a VPC Link to expose it without a public IP.

1. Create a **Network Load Balancer** (NLB) in front of your internal service.
2. Create a **VPC Link** in API Gateway pointing to that NLB.
3. Create an API Gateway **HTTP API** with a VPC Link integration.
4. Deploy the stage — API Gateway gives you a public `https://xxx.execute-api.<region>.amazonaws.com/` URL.
5. Secure it with an **API key** or **IAM auth**, then store the key in BotPlexus Secrets and reference it as `{{secrets.AWS_API_KEY}}` in the tool spec `Authorization` header.

---

### SSRF Allowlist

By default, BotPlexus blocks requests to private IP ranges (10.x, 172.16–31.x, 192.168.x, 127.x, and link-local) to prevent server-side request forgery.  
All three patterns above route traffic through a public endpoint, so they work within this constraint — your internal service is never directly targeted.

---

## See Also

- [Monitoring & metrics](monitoring.md)
- [Neon database setup](NEON_SETUP.md)
- Dashboard → Agent → Audit Log for a full history of every tool execution
- Dashboard → Agent → Compliance for outbound HTTP call records
