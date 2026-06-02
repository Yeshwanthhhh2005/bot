#!/usr/bin/env bash
# ============================================================================
# BotPlexus — one-command deploy to Cloud Run
# ----------------------------------------------------------------------------
# Use this for the FIRST deploy (before Cloud Build / GitHub Actions are
# wired up) and for emergency deploys when CI is down. After the first run,
# day-to-day deploys go through cloudbuild.yaml or .github/workflows/deploy.yml.
#
# Prereqs (one-time per machine):
#   - gcloud CLI installed and authenticated: gcloud auth login
#   - docker installed and running
#   - You've created the Artifact Registry repo:
#       gcloud artifacts repositories create botgpt --repository-format=docker --location=$REGION
#   - You've configured docker to push to it:
#       gcloud auth configure-docker $REGION-docker.pkg.dev
#   - You've created the Cloud Run service ONCE (with all env vars):
#       see docs/DEPLOY.md "First deploy" section
#   - You have a .env.production file filled in (see .env.production.template)
#
# Usage:
#   scripts/deploy.sh staging       # deploy current commit to staging
#   scripts/deploy.sh prod          # deploy current commit to prod (no traffic)
#   scripts/deploy.sh prod --promote  # also shift 100% traffic immediately
# ============================================================================

set -euo pipefail

# ── Config (override via env vars) ──────────────────────────────────────────
PROJECT_ID="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID env var}"
REGION="${GCP_REGION:-asia-south1}"
REPO="${ARTIFACT_REPO:-botgpt}"
STAGING_SERVICE="${STAGING_SERVICE:-botgpt-staging}"
PROD_SERVICE="${PROD_SERVICE:-botgpt-prod}"

# ── Args ────────────────────────────────────────────────────────────────────
TARGET="${1:-}"
PROMOTE_FLAG="${2:-}"
if [[ "$TARGET" != "staging" && "$TARGET" != "prod" ]]; then
  echo "Usage: $0 {staging|prod} [--promote]" >&2
  exit 1
fi

SERVICE=$([[ "$TARGET" == "prod" ]] && echo "$PROD_SERVICE" || echo "$STAGING_SERVICE")
SHORT_SHA=$(git rev-parse --short HEAD)
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}/api:${SHORT_SHA}"
IMAGE_LATEST="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}/api:latest"

# Vite needs these inlined at docker-build time. Pull from local
# .env.production (gitignored — never committed).
if [[ ! -f .env.production ]]; then
  echo "Missing .env.production. Copy .env.production.template and fill it in." >&2
  exit 1
fi
# shellcheck disable=SC1091
set -a; source .env.production; set +a

echo "──────────────────────────────────────────────────"
echo "Target:     $TARGET"
echo "Service:    $SERVICE"
echo "Region:     $REGION"
echo "Image:      $IMAGE"
echo "Promote:    ${PROMOTE_FLAG:-no}"
echo "──────────────────────────────────────────────────"

# ── 1. Tests (skip with SKIP_TESTS=1) ──────────────────────────────────────
if [[ "${SKIP_TESTS:-}" != "1" ]]; then
  echo "[1/5] Running tests…"
  python -m pytest server/tests/ -q --no-header --maxfail=10
else
  echo "[1/5] Tests skipped (SKIP_TESTS=1)"
fi

# ── 2. Build image ──────────────────────────────────────────────────────────
echo "[2/5] Building Docker image…"
docker build \
  --build-arg VITE_SUPABASE_URL="${VITE_SUPABASE_URL:-}" \
  --build-arg VITE_SUPABASE_ANON_KEY="${VITE_SUPABASE_ANON_KEY:-}" \
  --build-arg VITE_API_BASE_URL="${VITE_API_BASE_URL:-}" \
  --build-arg VITE_RELEASE="$SHORT_SHA" \
  -t "$IMAGE" -t "$IMAGE_LATEST" .

# ── 3. Push ─────────────────────────────────────────────────────────────────
echo "[3/5] Pushing to Artifact Registry…"
docker push "$IMAGE"
docker push "$IMAGE_LATEST"

# ── 4. Deploy ───────────────────────────────────────────────────────────────
echo "[4/5] Deploying to $SERVICE…"
DEPLOY_ARGS=(
  --image "$IMAGE"
  --region "$REGION"
  --platform managed
  --revision-suffix "$SHORT_SHA"
  --quiet
)
if [[ "$TARGET" == "prod" && "$PROMOTE_FLAG" != "--promote" ]]; then
  # Prod deploys default to 0% traffic — manual promotion via scripts/promote.sh.
  DEPLOY_ARGS+=(--no-traffic)
fi
gcloud run deploy "$SERVICE" "${DEPLOY_ARGS[@]}"

# ── 5. Verify ───────────────────────────────────────────────────────────────
echo "[5/5] Verifying…"
SERVICE_URL=$(gcloud run services describe "$SERVICE" \
  --region "$REGION" \
  --format='value(status.url)')
echo "Service URL: $SERVICE_URL"
if [[ "$TARGET" == "staging" ]] || [[ "$PROMOTE_FLAG" == "--promote" ]]; then
  echo "Running smoke test against $SERVICE_URL…"
  sleep 15  # warm-up
  python scripts/smoke_test.py "$SERVICE_URL"
fi

echo "──────────────────────────────────────────────────"
echo "✓ Deploy complete"
if [[ "$TARGET" == "prod" && "$PROMOTE_FLAG" != "--promote" ]]; then
  echo ""
  echo "Revision deployed with 0% traffic. To promote:"
  echo "  scripts/promote.sh prod $SHORT_SHA"
fi
