# BotPlexus — GCP Deploy Guide

Concrete, step-by-step deploy to **Google Cloud Platform** with CI/CD wired up. Pairs with the generic [`DEPLOY.md`](DEPLOY.md) (which covers env vars, secrets policy, performance baselines).

The repo ships with two ready CI/CD pipelines — pick one:
- **Cloud Build** ([`cloudbuild.yaml`](../cloudbuild.yaml)) — native GCP, simplest to wire up
- **GitHub Actions** ([`.github/workflows/deploy.yml`](../.github/workflows/deploy.yml)) — if you prefer it or want CI on every PR

And three local scripts for the first/emergency deploys:
- [`scripts/deploy.sh`](../scripts/deploy.sh) — one-command build + push + deploy
- [`scripts/promote.sh`](../scripts/promote.sh) — shift traffic to a new revision (or rollback)
- [`scripts/smoke_test.py`](../scripts/smoke_test.py) — post-deploy verification

---

## 0. One-time GCP setup

Replace `$PROJECT_ID` and `$REGION` (e.g. `asia-south1`) with your values.

```bash
# Enable required APIs
gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  cloudbuild.googleapis.com \
  secretmanager.googleapis.com \
  certificatemanager.googleapis.com \
  dns.googleapis.com

# Artifact Registry repo for Docker images
gcloud artifacts repositories create botgpt \
  --repository-format=docker \
  --location=$REGION

# Configure local docker to push there
gcloud auth configure-docker $REGION-docker.pkg.dev

# Runtime service account that Cloud Run runs as
gcloud iam service-accounts create botgpt-runtime \
  --display-name="BotPlexus Cloud Run runtime"

# Grant it Secret Manager access (so it can read DB_URL, OPENAI_API_KEY, etc.)
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:botgpt-runtime@$PROJECT_ID.iam.gserviceaccount.com" \
  --role="roles/secretmanager.secretAccessor"

# Grant Cloud Build the rights to deploy
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')@cloudbuild.gserviceaccount.com" \
  --role="roles/run.admin"

gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')@cloudbuild.gserviceaccount.com" \
  --role="roles/iam.serviceAccountUser"
```

---

## 1. Secrets — upload to Secret Manager

Copy [`.env.production.template`](../.env.production.template) → `.env.production`, fill it in, then push each value:

```bash
# Example for one secret. Repeat for every variable in .env.production.
echo -n "$DATABASE_URL" | gcloud secrets create DATABASE_URL --data-file=-
echo -n "$OPENAI_API_KEY" | gcloud secrets create OPENAI_API_KEY --data-file=-
echo -n "$SUPABASE_JWT_SECRET" | gcloud secrets create SUPABASE_JWT_SECRET --data-file=-
echo -n "$STRIPE_SECRET_KEY" | gcloud secrets create STRIPE_SECRET_KEY --data-file=-
echo -n "$STRIPE_WEBHOOK_SECRET" | gcloud secrets create STRIPE_WEBHOOK_SECRET --data-file=-
# Razorpay — live payment gateway (INR). KEY_ID is public (also sent to the
# browser via /api/billing/plans) but kept here so all billing creds rotate in
# one place. KEY_SECRET and WEBHOOK_SECRET must never reach the frontend.
echo -n "$RAZORPAY_KEY_ID"        | gcloud secrets create RAZORPAY_KEY_ID --data-file=-
echo -n "$RAZORPAY_KEY_SECRET"    | gcloud secrets create RAZORPAY_KEY_SECRET --data-file=-
echo -n "$RAZORPAY_WEBHOOK_SECRET" | gcloud secrets create RAZORPAY_WEBHOOK_SECRET --data-file=-
echo -n "$AWS_ACCESS_KEY_ID" | gcloud secrets create AWS_ACCESS_KEY_ID --data-file=-
echo -n "$AWS_SECRET_ACCESS_KEY" | gcloud secrets create AWS_SECRET_ACCESS_KEY --data-file=-

# Vite build-time secrets (public, but managed centrally so they're one place to rotate):
echo -n "$VITE_SUPABASE_URL"      | gcloud secrets create VITE_SUPABASE_URL --data-file=-
echo -n "$VITE_SUPABASE_ANON_KEY" | gcloud secrets create VITE_SUPABASE_ANON_KEY --data-file=-
echo -n "$VITE_API_BASE_URL"      | gcloud secrets create VITE_API_BASE_URL --data-file=-
```

**Rotation:** to update a value, push a new version:
```bash
echo -n "$NEW_VALUE" | gcloud secrets versions add SECRET_NAME --data-file=-
```
Cloud Run picks up the new version on the next deploy (or immediately if you mount with `--set-secrets=SECRET_NAME=SECRET_NAME:latest`).

---

## 2. DNS — point your domain at GCP

In Cloud DNS (or your existing DNS provider) create these records:

| Subdomain | Type | Target |
|---|---|---|
| `api.botgpt.ai` | CNAME | `ghs.googlehosted.com` (Cloud Run domain mapping) |
| `widget.botgpt.ai` | CNAME | `c.storage.googleapis.com` (Cloud Storage bucket) |
| `app.botgpt.ai` | CNAME | Firebase Hosting / Vercel / wherever the dashboard SPA lives |

DNS propagation: 5–60 minutes typical. Verify with `dig api.botgpt.ai`.

---

## 3. First deploy (manual, before CI is set up)

```bash
# Fill in .env.production from the template
cp .env.production.template .env.production
vi .env.production   # fill in every REQUIRED value

# Set the two env vars deploy.sh reads
export GCP_PROJECT_ID=your-project-id
export GCP_REGION=asia-south1

# Deploy to staging
bash scripts/deploy.sh staging

# Verify
bash scripts/smoke_test.py https://api-staging.botgpt.ai

# Deploy to prod (deploys with 0% traffic — manual promote needed)
bash scripts/deploy.sh prod

# Promote prod to 100% after eyeballing
bash scripts/promote.sh prod $(git rev-parse --short HEAD)
```

The first `gcloud run deploy` call will prompt to create the service if it doesn't exist. Accept the defaults; you can tune below.

---

## 4. Cloud Run tuning (post-first-deploy)

```bash
# Run these against both staging and prod services. Adjust min-instances for cost
# vs cold-start tradeoff:
#   min-instances=0  →  cheap, but first request after idle pays 5-8s cold start
#   min-instances=1  →  ~$15/month, no cold starts
#   min-instances=2  →  redundancy for zero-downtime deploys, ~$30/month
gcloud run services update botgpt-prod \
  --region=$REGION \
  --min-instances=2 \
  --max-instances=20 \
  --concurrency=80 \
  --cpu=2 \
  --memory=2Gi \
  --timeout=120 \
  --service-account=botgpt-runtime@$PROJECT_ID.iam.gserviceaccount.com \
  --ingress=all \
  --set-env-vars="ENVIRONMENT=production,WEB_CONCURRENCY=2,STORAGE_BACKEND=s3,PUBLIC_BASE_URL=https://api.botgpt.ai,WIDGET_BASE_URL=https://widget.botgpt.ai,CORS_ORIGINS=https://app.botgpt.ai,S3_BUCKET=botgpt-prod-uploads,S3_REGION=us-east-1,REQUIRE_ASYMMETRIC_JWT=true" \
  --set-secrets="DATABASE_URL=DATABASE_URL:latest,OPENAI_API_KEY=OPENAI_API_KEY:latest,SUPABASE_JWT_SECRET=SUPABASE_JWT_SECRET:latest,STRIPE_SECRET_KEY=STRIPE_SECRET_KEY:latest,STRIPE_WEBHOOK_SECRET=STRIPE_WEBHOOK_SECRET:latest,RAZORPAY_KEY_ID=RAZORPAY_KEY_ID:latest,RAZORPAY_KEY_SECRET=RAZORPAY_KEY_SECRET:latest,RAZORPAY_WEBHOOK_SECRET=RAZORPAY_WEBHOOK_SECRET:latest,AWS_ACCESS_KEY_ID=AWS_ACCESS_KEY_ID:latest,AWS_SECRET_ACCESS_KEY=AWS_SECRET_ACCESS_KEY:latest"
```

---

## 5. Database migrations

Migrations are NOT auto-run by the Docker image (intentional — gives you a chance to back up first). Run from any machine that can reach the DB:

```bash
# Set DATABASE_URL to point at the prod DB
export DATABASE_URL="$(gcloud secrets versions access latest --secret=DATABASE_URL)"

# Apply migrations
alembic upgrade head
```

For a clean cut-over, run migrations **before** promoting the new prod revision.

---

## 6. Wire up CI/CD

### Option A — Cloud Build (recommended for GCP)

```bash
# Create a build trigger that runs on push to main
gcloud builds triggers create github \
  --repo-name=BotPlexus \
  --repo-owner=YOUR_GITHUB_ORG \
  --branch-pattern="^main$" \
  --build-config=cloudbuild.yaml \
  --substitutions=_REGION=$REGION,_STAGING_URL=https://api-staging.botgpt.ai
```

Cloud Build will now run on every push to main: tests → image build → push → staging deploy → smoke test → prod deploy (0% traffic). Promote manually with `scripts/promote.sh`.

### Option B — GitHub Actions

```bash
# Create the Workload Identity Federation pool + provider (avoids JSON keys)
gcloud iam workload-identity-pools create "github-actions" \
  --location=global \
  --display-name="GitHub Actions"

gcloud iam workload-identity-pools providers create-oidc "github" \
  --location=global \
  --workload-identity-pool=github-actions \
  --display-name="GitHub provider" \
  --issuer-uri="https://token.actions.githubusercontent.com" \
  --attribute-mapping="google.subject=assertion.sub,attribute.actor=assertion.actor,attribute.repository=assertion.repository"

# Bind the GitHub repo to the runtime service account
gcloud iam service-accounts add-iam-policy-binding \
  botgpt-runtime@$PROJECT_ID.iam.gserviceaccount.com \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')/locations/global/workloadIdentityPools/github-actions/attribute.repository/YOUR_ORG/BotPlexus"
```

Set repo secrets in GitHub:
- `GCP_PROJECT_ID`
- `GCP_REGION`
- `GCP_WORKLOAD_IDENTITY_PROVIDER` — full resource name from the command above
- `GCP_SERVICE_ACCOUNT` — `botgpt-runtime@$PROJECT_ID.iam.gserviceaccount.com`
- `STAGING_URL` — `https://api-staging.botgpt.ai`
- `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, `VITE_API_BASE_URL`

Pushes to `main` now auto-deploy via [`.github/workflows/deploy.yml`](../.github/workflows/deploy.yml).

---

## 7. Promotion + rollback

After every CI run, the new revision is live in staging and deployed to prod with **0% traffic**. To promote:

```bash
# Local
bash scripts/promote.sh prod $(git rev-parse --short HEAD)

# GitHub Actions: Actions → Deploy → Run workflow → action=promote-to-prod → revision_suffix=abc1234
```

To rollback:

```bash
# Local
bash scripts/promote.sh rollback

# GitHub Actions: Actions → Deploy → Run workflow → action=rollback-prod
```

Rollback shifts 100% traffic to the previous READY revision in ~5 seconds.

---

## 8. Cloud CDN for widget.v1.js (optional, recommended)

Splitting `widget.botgpt.ai` (CDN) from `api.botgpt.ai` (Cloud Run) cuts widget-load latency for non-Indian visitors by ~200ms. The code is ready for it (`WIDGET_BASE_URL` env var). Setup:

```bash
# Bucket + public read
gsutil mb -l $REGION gs://botgpt-widget-cdn
gsutil iam ch allUsers:objectViewer gs://botgpt-widget-cdn

# Upload the widget script (do this on every deploy via a Cloud Build step)
gsutil cp server/static/widget.js gs://botgpt-widget-cdn/widget.v1.js
gsutil setmeta -h "Cache-Control:public, max-age=86400" \
              -h "Cross-Origin-Resource-Policy:cross-origin" \
              gs://botgpt-widget-cdn/widget.v1.js

# Create the Cloud CDN load balancer + cert (see GCP docs)

# Then set WIDGET_BASE_URL in the Cloud Run env
gcloud run services update botgpt-prod \
  --region=$REGION \
  --update-env-vars=WIDGET_BASE_URL=https://widget.botgpt.ai
```

---

## 9. Monitoring & alerts

After first deploy, set up these Cloud Monitoring alerts (15 min in the console):

| Metric | Threshold | Why |
|---|---|---|
| Cloud Run 5xx rate | > 1% sustained 5 min | catches broken deploys + DB outages |
| Cloud Run request latency p95 | > 5s sustained 5 min | catches LLM degradation |
| Cloud Run instance count | > 0.8 × max-instances | autoscaling about to cap |
| Cloud SQL CPU | > 80% | DB about to choke |
| Uptime check (`/ready`) | fail 2 of 3 | hard liveness |

---

## 10. Post-deploy checklist (every release)

- [ ] CI pipeline green
- [ ] `scripts/smoke_test.py https://api.botgpt.ai` exits 0
- [ ] Open https://app.botgpt.ai, log in, generate an embed snippet
- [ ] Paste the snippet into a real third-party HTTPS page (a GitHub Pages site works), confirm widget loads + chat works
- [ ] Test a Stripe checkout in test mode (use card `4242 4242 4242 4242`)
- [ ] Check Sentry — should be silent for 5 min after deploy
- [ ] Check Cloud Monitoring — error rate, latency stable
- [ ] Update [`CHANGELOG.md`](../CHANGELOG.md) (if you keep one)
