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
# A new SA can take a few seconds to show up in IAM, so retry.
for i in 1 2 3 4 5 6; do
  if gcloud projects add-iam-policy-binding "$GCP_PROJECT" --member "serviceAccount:${SA}" \
      --role roles/secretmanager.secretAccessor --condition None >/dev/null 2>&1; then break; fi
  if [[ $i == 6 ]]; then echo "IAM binding failed" >&2; exit 1; fi
  echo "waiting for service account to propagate ($i)"; sleep 10
done

# Dedicated Cloud Build SA with only what a build needs (new projects give the default one no roles,
# and granting the compute SA Editor would be far too broad).
BSA="scout-build@${GCP_PROJECT}.iam.gserviceaccount.com"
gcloud iam service-accounts describe "$BSA" --project "$GCP_PROJECT" >/dev/null 2>&1 || \
  gcloud iam service-accounts create scout-build --display-name "Exposure Scout builds" --project "$GCP_PROJECT"
for role in roles/storage.objectViewer roles/artifactregistry.writer roles/logging.logWriter; do
  for i in 1 2 3 4 5 6; do
    if gcloud projects add-iam-policy-binding "$GCP_PROJECT" --member "serviceAccount:${BSA}" \
        --role "$role" --condition None >/dev/null 2>&1; then break; fi
    if [[ $i == 6 ]]; then echo "IAM binding $role failed" >&2; exit 1; fi
    echo "waiting for build service account to propagate ($i)"; sleep 10
  done
done
echo "setup done for ${GCP_PROJECT}"
