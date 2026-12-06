#!/usr/bin/env bash
# Build on Cloud Build and deploy to Cloud Run. Secrets come from Secret Manager, never from this file.
# Usage: GCP_PROJECT=... ./deploy/deploy.sh
# CAPMAP:DEPLOY:start
set -euo pipefail

: "${GCP_PROJECT:?set GCP_PROJECT}"
REGION="${REGION:-us-west1}"
SERVICE="${SERVICE:-exposure-scout}"
REPO="${REPO:-scout}"
SHA="$(git rev-parse --short HEAD)"
if [[ -n "$(git status --porcelain)" ]]; then SHA="${SHA}-dirty"; fi
IMAGE="${REGION}-docker.pkg.dev/${GCP_PROJECT}/${REPO}/${SERVICE}:${SHA}"

# --no-cpu-throttling: runs execute in a background task after the POST returns; with throttling on,
# Cloud Run gives that task almost no CPU between requests. min-instances 0 keeps the cost small.
# Secrets that exist in Secret Manager get mounted as env vars. Missing ones are skipped, so C0 can ship
# before the DB and NIM key exist.
SECRETS=(DATABASE_URL_AGENT_RO DATABASE_URL_WRITER DATABASE_URL_LOG DATABASE_URL_CKPT NIM_API_KEY SCOUT_ADMIN_TOKEN SEC_USER_AGENT)
SECRET_FLAGS=()
for s in "${SECRETS[@]}"; do
  if gcloud secrets describe "$s" --project "$GCP_PROJECT" >/dev/null 2>&1; then
    SECRET_FLAGS+=("${s}=${s}:latest")
  fi
done
# Model ids are config, not secrets: read them from .env (or the environment) and pass them through.
ENV_VARS="SCOUT_ENV=prod,DISPLAY_TZ=America/Los_Angeles,GIT_SHA=${SHA}"
for v in MODEL_PLAN MODEL_EXTRACT MODEL_GRADE MODEL_BACKUP NIM_STRUCTURED_MODE MAX_ROUNDS MAX_SUBQUESTIONS \
         MAX_REVISIONS MAX_TOKENS_PER_RUN; do
  val="${!v:-}"
  if [[ -z "$val" && -f .env ]]; then val="$( (grep -E "^${v}=" .env || true) | head -1 | cut -d= -f2- | tr -d '"')"; fi
  if [[ -n "$val" ]]; then ENV_VARS="${ENV_VARS},${v}=${val}"; fi
done
SECRET_ARG=""
if ((${#SECRET_FLAGS[@]})); then SECRET_ARG="--set-secrets=$(IFS=,; echo "${SECRET_FLAGS[*]}")"; fi

gcloud builds submit --project "$GCP_PROJECT" --region "$REGION" \
  --service-account "projects/${GCP_PROJECT}/serviceAccounts/scout-build@${GCP_PROJECT}.iam.gserviceaccount.com" \
  --config deploy/cloudbuild.yaml --substitutions "_IMAGE=${IMAGE},_SHA=${SHA}" .

# shellcheck disable=SC2086
gcloud run deploy "$SERVICE" --project "$GCP_PROJECT" --region "$REGION" \
  --image "$IMAGE" \
  --service-account "scout-run@${GCP_PROJECT}.iam.gserviceaccount.com" \
  --allow-unauthenticated \
  --min-instances 0 --max-instances 2 --concurrency 20 \
  --cpu 1 --memory 1Gi --timeout 600 \
  --no-cpu-throttling \
  --set-env-vars "${ENV_VARS}" \
  ${SECRET_ARG}

URL="$(gcloud run services describe "$SERVICE" --project "$GCP_PROJECT" --region "$REGION" --format 'value(status.url)')"
echo "deployed ${SHA} to ${URL}"
curl -fsS --max-time 20 "${URL}/health" && echo
# CAPMAP:DEPLOY:end
