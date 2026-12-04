#!/usr/bin/env bash
# One-time GCP setup. Creates resources: run only after Agam OKs it.
# Usage: GCP_PROJECT=... ./deploy/setup_gcp.sh
set -euo pipefail
: "${GCP_PROJECT:?set GCP_PROJECT}"
REGION="${REGION:-us-west1}"
SA="scout-run@${GCP_PROJECT}.iam.gserviceaccount.com"

gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com logging.googleapis.com --project "$GCP_PROJECT"

gcloud artifacts repositories describe scout --location "$REGION" --project "$GCP_PROJECT" >/dev/null 2>&1 || \
  gcloud artifacts repositories create scout --repository-format docker --location "$REGION" --project "$GCP_PROJECT"

gcloud iam service-accounts describe "$SA" --project "$GCP_PROJECT" >/dev/null 2>&1 || \
  gcloud iam service-accounts create scout-run --display-name "Exposure Scout runtime" --project "$GCP_PROJECT"

# Runtime SA reads secrets only. Nothing else.
gcloud projects add-iam-policy-binding "$GCP_PROJECT" --member "serviceAccount:${SA}" \
  --role roles/secretmanager.secretAccessor --condition None >/dev/null
echo "setup done for ${GCP_PROJECT}"
