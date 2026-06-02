# BotPlexus — Operational Runbook

For on-call. Find the closest matching symptom; follow the steps.

---

## "The service is down"

1. Check `GET /health` against each region.
2. If 200 from at least one pod: it's a partial outage. Check `GET /ready`.
3. If readiness is failing on `database: unreachable`: see "Postgres unavailable".
4. If readiness is failing on `openai: key_not_set`: someone rotated the OpenAI key without redeploying. Roll back env.

## Postgres unavailable

Symptoms: 503 on every authenticated route, `/ready` reports `database: unreachable`, Sentry shows `init_db` retry loop.

1. Check Neon status page.
2. If Neon is up: check pod IP isn't blocked (Neon IP allowlist).
3. Verify `DATABASE_URL` resolves and credentials are correct via `psql` from a bastion.
4. Connection pool exhausted? Look for `too many clients` in logs. Restart pods to free leaked conns; tune `DATABASE_POOL_MAX_SIZE`.

## OpenAI is down or slow

Symptoms: agentic turns time out; users see "Stream error" toasts; SSE streams hang.

1. Check status.openai.com.
2. Our LLM client has a 60s timeout + 2 retries (`server/llm_client.py`). Persistent 5xx is real outage.
3. Mitigation: switch agentic projects to Anthropic models temporarily. Toggle `projects.agentic_model = 'claude-sonnet-4-6'` for affected tenants (requires ANTHROPIC_API_KEY).
4. Communicate via status page.

## Tool execution failing for one tenant

Symptoms: customer complaints, `tool_executions.status = 'error'` spike for one project_id.

1. `SELECT tool_id, status, count(*) FROM tool_executions WHERE project_id = $1 AND created_at > now() - interval '15 minutes' GROUP BY 1, 2`
2. Inspect `tool_egress_log` for the same window — is the upstream returning 5xx?
3. If circuit breaker is open: in-memory state; restart the pod or `DELETE FROM <breaker state>` once Redis-backed.
4. If SSRF guard is rejecting: customer's tool URL resolves to a private IP. Reach out, ask them to fix.

## Spend cap reached for a tenant

Symptoms: customer reports "Monthly spend cap reached" 402.

1. Confirm the cap: `SELECT monthly_usd_budget FROM projects WHERE id = $1`.
2. Confirm spend: `SELECT SUM(cost_usd) FROM agentic_turns WHERE project_id = $1 AND created_at >= date_trunc('month', now())`.
3. Bump `monthly_usd_budget` after explicit customer approval. Don't silently raise.

## A customer requests data erasure (GDPR Article 17)

1. Get the customer_id from the dashboard → Customers → search by email.
2. As a project member with `manage_config` permission: `DELETE /api/projects/{project_id}/customers/{customer_id}` — endpoint handles the full cascade (messages, sessions, memory, tool_executions, tool_egress_log, agentic_turns, customer row).
3. Audit-log entry `customer.erase` records the deletion event without retaining PII.
4. Object store: if any uploaded attachments were tied to the customer, schedule a deletion via the storage backend.

## A customer requests their data (GDPR Article 20)

1. `GET /api/projects/{project_id}/customers/{customer_id}/export` returns plain JSON.
2. Deliver via a secure channel (signed S3 URL with short TTL is fine).

## Rotating credentials

### OpenAI API key

1. Mint a new key in the OpenAI dashboard.
2. Update `OPENAI_API_KEY` in the orchestrator (Railway/Vercel/k8s secret).
3. Trigger a rolling restart.
4. After all pods are running on the new key, revoke the old one.

### Supabase JWT secret

1. Rotate in Supabase Dashboard → Settings → API → JWT Secret.
2. Update `SUPABASE_JWT_SECRET`. Restart pods.
3. All users will be signed out. The frontend has a refresh-on-401 path that re-validates; some will need to re-login.
4. ES256 (JWKS) tokens are unaffected.

### Database password

1. Neon Dashboard → Roles → reset password.
2. Update `DATABASE_URL` in env. Rolling restart.
3. Verify with `SELECT 1` from each pod.

### BOTGPT_SECRETS_KEY (workspace_secrets encryption)

⚠️ This is irreversible. Rotating without a re-encryption pass renders every stored workspace_secret unreadable.

1. Build a one-off re-encryption job that:
   - reads each row of `workspace_secrets` with the OLD key
   - re-encrypts with the NEW key
   - writes back
2. Switch the env var AFTER the job completes.

## Incident: leaked secret

1. **Rotate the affected credential immediately** (see above).
2. Audit access:
   - OpenAI: revoke key + check the usage dashboard for unexpected spend.
   - Supabase: check authentication logs for non-standard issuance.
   - DB: check `pg_stat_activity` for unfamiliar source IPs; force-disconnect.
3. File an incident ticket. Notify affected customers within 72 hours if PII was accessed.

## Widget reconnect (UX known-issue)

The browser widget does not auto-reconnect SSE streams on transient network loss; users see "Something went wrong" and must retry manually. Tracked as a follow-up. Workaround: customers can refresh the page.

## Migration troubleshooting

If `alembic upgrade head` fails:

1. Read the error. Most common: a column already exists because a fresh DB ran `schema.sql` at boot and then alembic tried to add the same column. Run `alembic stamp 013` (or the relevant head) and try the next migration.
2. Never edit a merged migration. Always create a fix-up revision.

## Logs & metrics

- `prometheus-client` exposes `/metrics` (no auth — make sure it's only reachable from the metrics scraper).
- Sentry receives unhandled exceptions and 500s with `request_id` correlation IDs.
- `analytics.jsonl` (dev only) is rotated at 50MB.
