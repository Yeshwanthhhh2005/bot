#!/usr/bin/env bash
# ============================================================================
# BotPlexus — promote a Cloud Run revision to 100% traffic
# ----------------------------------------------------------------------------
# After scripts/deploy.sh prod (which deploys with --no-traffic), use this to
# shift 100% of traffic to the new revision. Split out so a human eyeballs
# staging before promoting.
#
# Usage:
#   scripts/promote.sh prod abc1234       # promote to 100%
#   scripts/promote.sh prod abc1234 50    # canary at 50% (50% to previous)
#   scripts/promote.sh rollback           # rollback to previous revision
# ============================================================================

set -euo pipefail

PROJECT_ID="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID env var}"
REGION="${GCP_REGION:-asia-south1}"
PROD_SERVICE="${PROD_SERVICE:-botgpt-prod}"

if [[ "${1:-}" == "rollback" ]]; then
  # Identify the currently-serving revision and the one before it.
  CURRENT=$(gcloud run services describe "$PROD_SERVICE" \
    --region "$REGION" \
    --format='value(status.traffic[?percent=100].revisionName)' | head -1)
  PREVIOUS=$(gcloud run revisions list \
    --service "$PROD_SERVICE" \
    --region "$REGION" \
    --format='value(metadata.name)' \
    --sort-by '~metadata.creationTimestamp' \
    --limit 5 | grep -v "^$CURRENT$" | head -1)
  if [[ -z "$PREVIOUS" ]]; then
    echo "ERROR: No previous revision found." >&2
    exit 1
  fi
  echo "Rolling back: $CURRENT → $PREVIOUS"
  read -p "Confirm (yes/N)? " ans
  [[ "$ans" == "yes" ]] || { echo "Aborted."; exit 1; }
  gcloud run services update-traffic "$PROD_SERVICE" \
    --region "$REGION" \
    --to-revisions "$PREVIOUS=100" \
    --quiet
  echo "✓ Rolled back to $PREVIOUS"
  exit 0
fi

TARGET="${1:-}"
SUFFIX="${2:-}"
PERCENT="${3:-100}"

if [[ "$TARGET" != "prod" || -z "$SUFFIX" ]]; then
  echo "Usage: $0 prod <revision-suffix> [percent]" >&2
  echo "       $0 rollback" >&2
  exit 1
fi

REVISION="$PROD_SERVICE-$SUFFIX"

echo "Service:    $PROD_SERVICE"
echo "Revision:   $REVISION"
echo "Percent:    $PERCENT"
echo ""
read -p "Promote $REVISION to $PERCENT% traffic? (yes/N) " ans
[[ "$ans" == "yes" ]] || { echo "Aborted."; exit 1; }

gcloud run services update-traffic "$PROD_SERVICE" \
  --region "$REGION" \
  --to-revisions "$REVISION=$PERCENT" \
  --quiet

echo "✓ Promoted $REVISION to $PERCENT%"
