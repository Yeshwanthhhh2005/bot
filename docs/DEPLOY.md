# BotPlexus — Production Deploy Guide

This is the canonical deployment runbook. If a step here disagrees with code
comments or README, this document wins.

## 0. Prerequisites

- A Neon Postgres database (or any Postgres ≥ 14 with pgvector installed).
- An OpenAI API key.
- A Supabase project (auth).
- An object store (S3, Cloudflare R2, or MinIO) — never use `STORAGE_BACKEND=local` in production.
- A managed Redis (optional but strongly recommended for the rate limiter and circuit breaker).
- A Sentry DSN (optional but strongly recommended).
- A container host that can serve HTTPS (Railway, Fly.io, Render, ECS, k8s, etc.).

## 1. Secrets

The application reads every secret from environment variables. **Never** ship a `.env` file in your container image. The Docker image refuses to start in production if it detects unsafe configuration.

Minimum required env vars in production:

```
DATABASE_URL=postgresql://...
OPENAI_API_KEY=sk-proj-...
SUPABASE_JWT_SECRET=...
VITE_SUPABASE_URL=https://<project>.supabase.co
VITE_SUPABASE_ANON_KEY=eyJ...
CORS_ORIGINS=https://app.yourdomain.com,https://www.yourdomain.com
STORAGE_BACKEND=s3
S3_BUCKET=...
S3_REGION=...
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
ENVIRONMENT=production
```

Recommended additional vars:

```
REDIS_URL=rediss://...                # shared rate-limit / circuit-breaker state
SENTRY_DSN=https://...                # error tracking
TRUSTED_PROXIES=10.0.0.1,10.0.0.2     # immediate reverse-proxy IPs
REQUIRE_ASYMMETRIC_JWT=true           # refuse HS256 JWTs in prod
DEFAULT_MONTHLY_USD_BUDGET=50         # per-tenant spend cap in USD
DEFAULT_RETENTION_DAYS=180            # auto-purge horizon for chat / audit / egress
WEB_CONCURRENCY=2                     # uvicorn workers per pod
```

If any of `MOCK_BILLING`, `ALLOW_DEBUG_ENDPOINTS`, or `STORAGE_BACKEND=local` is set in production, the server refuses to boot.

## 2. Database

Apply migrations **before** the app starts.

```
alembic upgrade head
```

`alembic.ini` points at `server/migrations/`. Migrations 002–013 must be applied. `schema.sql` is run automatically at startup for fresh databases (`alembic stamp 013` afterwards if you bootstrapped via schema.sql).

## 3. Build the image

```
docker build \
  --build-arg VITE_SUPABASE_URL="$VITE_SUPABASE_URL" \
  --build-arg VITE_SUPABASE_ANON_KEY="$VITE_SUPABASE_ANON_KEY" \
  --build-arg VITE_API_BASE_URL="$VITE_API_BASE_URL" \
  -t botgpt:$(git rev-parse --short HEAD) .
```

Vite inlines `VITE_*` at build time; omitting these build args produces a bundle with empty Supabase config that **will not work in production**.

## 4. Run

```
docker run --rm \
  --env-file production.env \
  -p 5000:5000 \
  -v botgpt-uploads:/app/uploads \
  botgpt:$(git rev-parse --short HEAD)
```

`HEALTHCHECK` is wired to `GET /health` and Docker will mark the container unhealthy after three consecutive failures. Orchestrators should use:

- **Liveness:** `GET /health` (returns 200 if the process is alive)
- **Readiness:** `GET /ready` (returns 503 if the DB pool or OpenAI key is broken)

## 5. Post-deploy verification

1. `curl https://api.yourdomain.com/health` → 200.
2. `curl https://api.yourdomain.com/ready` → 200.
3. Log in via the dashboard. Upload a small text file. Issue a query. The widget on a test customer page returns an answer.
4. Watch Sentry / metrics for the first 30 minutes.

## 6. Rolling updates

- Build new image with the new git SHA tag.
- Apply migrations (forward-compatible — never destructive on a release branch).
- Roll pods one at a time. The readiness probe gates traffic.

## 7. Rolling back

- Re-deploy the previous image tag.
- DO NOT run `alembic downgrade` against production unless the migration is known to be reversible without data loss.

## 8. Secret rotation

See `docs/RUNBOOK.md` § "Rotating credentials" for the exact ritual. The short version:

- `OPENAI_API_KEY`: rotate in env, restart pods. Old key revoked after rollout.
- `SUPABASE_JWT_SECRET`: rotate in Supabase → env → restart. Active sessions invalidated; users re-login.
- `DATABASE_URL` password: rotate in Neon → env → rolling restart.
- `BOTGPT_SECRETS_KEY` (workspace_secrets encryption): never rotate without re-encrypting; see RUNBOOK.

## 9. Backups & DR

- Neon: point-in-time recovery enabled — verify retention horizon matches RPO.
- Object store: enable versioning on the upload bucket.
- Quarterly: practice a restore drill on a clean staging deployment.

## 10. Performance baselines

Target on a 2-vCPU pod, `WEB_CONCURRENCY=2`, 100 concurrent users:

- /api/widget/query/stream p95 < 4s end-to-end
- /api/projects/* p95 < 250ms
- /ready p95 < 100ms
