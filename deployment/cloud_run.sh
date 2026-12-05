#!/usr/bin/env bash
# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
#
# Build the container with Cloud Build and deploy it to Cloud Run (private by default).
#
# Required env: GOOGLE_CLOUD_PROJECT
# Optional env: GOOGLE_CLOUD_LOCATION (us-central1), CLOUD_RUN_SERVICE (claims-desk),
#               ARTIFACT_REPO (claims), CLOUD_RUN_SERVICE_ACCOUNT, DASHBOARD_TOKEN_SECRET,
#               CLAIMSDESK_MODEL
set -euo pipefail

: "${GOOGLE_CLOUD_PROJECT:?set GOOGLE_CLOUD_PROJECT}"
REGION="${GOOGLE_CLOUD_LOCATION:-us-central1}"
SERVICE="${CLOUD_RUN_SERVICE:-claims-desk}"
REPO="${ARTIFACT_REPO:-claims}"
IMAGE="${REGION}-docker.pkg.dev/${GOOGLE_CLOUD_PROJECT}/${REPO}/${SERVICE}:$(git rev-parse --short HEAD)"

cd "$(dirname "$0")/.."

gcloud artifacts repositories describe "$REPO" --location "$REGION" \
  --project "$GOOGLE_CLOUD_PROJECT" >/dev/null 2>&1 || \
  gcloud artifacts repositories create "$REPO" --repository-format docker \
    --location "$REGION" --project "$GOOGLE_CLOUD_PROJECT"

BUILD_CONFIG="$(mktemp)"
trap 'rm -f "$BUILD_CONFIG"' EXIT
cat >"$BUILD_CONFIG" <<EOF
steps:
  - name: gcr.io/cloud-builders/docker
    args: ["build", "-f", "deployment/Dockerfile", "-t", "${IMAGE}", "."]
images: ["${IMAGE}"]
EOF
gcloud builds submit . --config "$BUILD_CONFIG" --project "$GOOGLE_CLOUD_PROJECT" \
  --region "$REGION"

DEPLOY_ARGS=(
  --image "$IMAGE"
  --region "$REGION"
  --project "$GOOGLE_CLOUD_PROJECT"
  --no-allow-unauthenticated
  --set-env-vars "GOOGLE_CLOUD_PROJECT=${GOOGLE_CLOUD_PROJECT},GOOGLE_CLOUD_LOCATION=${REGION},CLAIMSDESK_MODEL=${CLAIMSDESK_MODEL:-gemini-2.5-flash}"
)
if [[ -n "${CLOUD_RUN_SERVICE_ACCOUNT:-}" ]]; then
  DEPLOY_ARGS+=(--service-account "$CLOUD_RUN_SERVICE_ACCOUNT")
fi
if [[ -n "${DASHBOARD_TOKEN_SECRET:-}" ]]; then
  # Mounted from Secret Manager at runtime; the value never touches this script.
  DEPLOY_ARGS+=(--set-secrets "DASHBOARD_TOKEN=${DASHBOARD_TOKEN_SECRET}:latest")
fi

gcloud run deploy "$SERVICE" "${DEPLOY_ARGS[@]}"
echo "Deployed ${SERVICE}. Dashboard at <service-url>/dashboard/, ADK API at <service-url>/run"
