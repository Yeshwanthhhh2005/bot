#!/usr/bin/env bash
# ============================================================================
# BotPlexus — quick test deploy to Cloud Run
# ----------------------------------------------------------------------------
# Minimal "throw it on Cloud Run and see what works" deploy. Differences from
# the production scripts/deploy.sh:
#
#   - ENVIRONMENT=staging (skips the production config validator → no S3 /
#     custom-domain / WIDGET_BASE_URL requirements)
#   - Reuses values from your existing .env (the dev one)
#   - Uses Cloud Run's auto-assigned HTTPS URL (no domain needed)
#   - Uploaded docs are EPHEMERAL — disappear on container restart (no S3 set up)
#   - Stripe/PhonePe endpoints will 503 if keys are missing (rest of app works)
#
# Use this to validate the embed + chat flow on the public internet before
# committing to the full production setup. Migrate to scripts/deploy.sh when
# you're ready for the polished launch.
#
# Usage:
#   export GCP_PROJECT_ID=your-project-id
#   bash scripts/quick-deploy.sh
# ============================================================================

set -euo pipefail

# ── Config ──────────────────────────────────────────────────────────────────
PROJECT_ID="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID env var (e.g. export GCP_PROJECT_ID=botgpt-test)}"
REGION="${GCP_REGION:-asia-south1}"
SERVICE="${SERVICE_NAME:-botgpt-test}"
REPO="${ARTIFACT_REPO:-botgpt}"

# ── Sanity ──────────────────────────────────────────────────────────────────
command -v gcloud >/dev/null 2>&1 || { echo "ERROR: gcloud CLI not installed. https://cloud.google.com/sdk/docs/install" >&2; exit 1; }
command -v docker >/dev/null 2>&1 || { echo "ERROR: docker not installed or not in PATH" >&2; exit 1; }
[[ -f .env ]] || { echo "ERROR: .env not found. Run from the project root with your current dev .env." >&2; exit 1; }

# ── Load .env so we can forward the keys to Cloud Run ──────────────────────
# We only care about a handful of values; rest is noise (or worse, secrets
# we don't want logged). Skip MOCK_BILLING — it's true in dev but staging
# shouldn't mock either.
set -a; source .env; set +a

# ── One-time GCP setup (idempotent) ────────────────────────────────────────
echo "[1/6] Enabling GCP APIs (no-op if already enabled)…"
gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  cloudbuild.googleapis.com \
  --project "$PROJECT_ID" \
  --quiet

echo "[2/6] Ensuring Artifact Registry repo exists…"
if ! gcloud artifacts repositories describe "$REPO" --location "$REGION" --project "$PROJECT_ID" >/dev/null 2>&1; then
  gcloud artifacts repositories create "$REPO" \
    --repository-format=docker \
    --location="$REGION" \
    --project="$PROJECT_ID" \
    --quiet
fi

echo "[3/6] Configuring docker auth for $REGION-docker.pkg.dev…"
gcloud auth configure-docker "$REGION-docker.pkg.dev" --quiet

# ── Build + push ────────────────────────────────────────────────────────────
SHORT_SHA=$(git rev-parse --short HEAD 2>/dev/null || echo "manual$(date +%s)")
IMAGE="$REGION-docker.pkg.dev/$PROJECT_ID/$REPO/api:$SHORT_SHA"

echo "[4/6] Building Docker image $IMAGE…"
docker build \
  --build-arg VITE_SUPABASE_URL="${VITE_SUPABASE_URL:-}" \
  --build-arg VITE_SUPABASE_ANON_KEY="${VITE_SUPABASE_ANON_KEY:-}" \
  --build-arg VITE_API_BASE_URL="" \
  --build-arg VITE_RELEASE="$SHORT_SHA-test" \
  -t "$IMAGE" .

echo "[5/6] Pushing image to Artifact Registry…"
docker push "$IMAGE"

# ── Deploy ──────────────────────────────────────────────────────────────────
# ENVIRONMENT=staging bypasses the prod validator.
# CORS_ORIGINS=* is intentional for a test deploy — widget endpoints have
#   their own per-project allowed_origins enforcement.
# STORAGE_BACKEND=local: uploads vanish on restart. Fine for chat-flow testing.
echo "[6/6] Deploying to Cloud Run service '$SERVICE'…"
gcloud run deploy "$SERVICE" \
  --image "$IMAGE" \
  --region "$REGION" \
  --project "$PROJECT_ID" \
  --platform managed \
  --allow-unauthenticated \
  --port 5000 \
  --memory 1Gi \
  --cpu 1 \
  --concurrency 80 \
  --timeout 120 \
  --min-instances 0 \
  --max-instances 5 \
  --set-env-vars="ENVIRONMENT=staging,WEB_CONCURRENCY=2,CORS_ORIGINS=*,STORAGE_BACKEND=local,DATABASE_URL=${DATABASE_URL:-},OPENAI_API_KEY=${OPENAI_API_KEY:-},SUPABASE_JWT_SECRET=${SUPABASE_JWT_SECRET:-},RAZORPAY_KEY_ID=${RAZORPAY_KEY_ID:-},RAZORPAY_KEY_SECRET=${RAZORPAY_KEY_SECRET:-},RAZORPAY_WEBHOOK_SECRET=${RAZORPAY_WEBHOOK_SECRET:-},STRIPE_SECRET_KEY=${STRIPE_SECRET_KEY:-},STRIPE_WEBHOOK_SECRET=${STRIPE_WEBHOOK_SECRET:-}" \
  --quiet

SERVICE_URL=$(gcloud run services describe "$SERVICE" --region "$REGION" --project "$PROJECT_ID" --format='value(status.url)')

# Tell Cloud Run to use this URL as its own PUBLIC_BASE_URL on the next deploy
# so the embed snippet generator returns the right host. Done as an update
# because we couldn't know the URL before the first deploy.
echo "Patching PUBLIC_BASE_URL=$SERVICE_URL into the service…"
gcloud run services update "$SERVICE" \
  --region "$REGION" \
  --project "$PROJECT_ID" \
  --update-env-vars="PUBLIC_BASE_URL=$SERVICE_URL" \
  --quiet

echo ""
echo "──────────────────────────────────────────────────"
echo "✓ Deploy complete"
echo ""
echo "Service URL:  $SERVICE_URL"
echo "Dashboard:    $SERVICE_URL/app  (after login)"
echo "Health:       $SERVICE_URL/health"
echo "Widget JS:    $SERVICE_URL/widget.v1.js"
echo "Embed config: $SERVICE_URL/api/embed/config"
echo ""
echo "Embed snippet (paste on any HTTPS site to test):"
echo "  <script src=\"$SERVICE_URL/widget.v1.js\""
echo "          data-project-id=\"YOUR-PROJECT-ID\""
echo "          data-api-base=\"$SERVICE_URL\"></script>"
echo ""
echo "Known limitations of THIS test deploy:"
echo "  - Uploaded documents vanish on container restart (no S3)"
echo "  - Stripe/PhonePe checkout returns 503 if keys aren't in .env"
echo "  - CORS_ORIGINS=* — fine for testing; lock down before real launch"
echo "  - ENVIRONMENT=staging — production validator is bypassed"
echo ""
echo "Smoke test:   python scripts/smoke_test.py $SERVICE_URL"
echo "──────────────────────────────────────────────────"
