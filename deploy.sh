#!/bin/bash
# Puts the app online with Google Cloud Run. Meant for Cloud Shell (https://shell.cloud.google.com), where gcloud is ready to use.
# It asks for each key once and keeps it in Secret Manager. Run it again after every change to release the new code.
# docs/deploy.md has the steps before this one, and how to roll back.
set -euo pipefail
cd "$(dirname "$0")"

REGION=asia-south1 # Mumbai
PROJECT=$(gcloud config get-value project 2>/dev/null)
[ -n "$PROJECT" ] || { echo "Choose your project first: gcloud config set project PROJECT_ID"; exit 1; }
NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
ACCOUNT="serviceAccount:$NUMBER-compute@developer.gserviceaccount.com" # the identity the app builds and runs as
URL="https://arzicheck-$NUMBER.$REGION.run.app"

echo "Turning on the Google services the app needs..."
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com sheets.googleapis.com cloudscheduler.googleapis.com
for role in run.builder secretmanager.secretAccessor; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member="$ACCOUNT" --role="roles/$role" --condition=None >/dev/null
done

SECRETS=""
save() { # NAME VALUE
  printf '%s' "$2" | gcloud secrets create "$1" --replication-policy=automatic --data-file=-
}
need() { # NAME QUESTION: asks for a value unless it is already saved. Typing stays hidden, and Enter skips it.
  if ! gcloud secrets describe "$1" >/dev/null 2>&1; then
    read -rsp "$2: " value && echo
    [ -n "$value" ] || { echo "  skipped"; return 0; }
    save "$1" "$value"
  fi
  SECRETS="$SECRETS,$1=$1:latest"
}

gcloud secrets describe SESSION_SECRET >/dev/null 2>&1 || save SESSION_SECRET "$(openssl rand -hex 32)"
SECRETS="SESSION_SECRET=SESSION_SECRET:latest"
need LLM_API_KEY "Groq API key"
need DATABASE_URL "Neon connection string (postgresql://...)"
echo "For Google sign-in, create an OAuth client with this redirect address: $URL/api/auth/google/callback"
echo "Press Enter at the next questions to leave it for later. The demo works without it."
need GOOGLE_CLIENT_ID "Google client ID"
need GOOGLE_CLIENT_SECRET "Google client secret"
need ADMIN_EMAILS "Your Google email address"
need OPERATOR_EMAILS "Operators' Google email addresses, separated by commas"
for name in LLM_API_KEY DATABASE_URL; do
  [[ "$SECRETS" == *",$name="* ]] || { echo "$name is needed. Run ./deploy.sh again when you have it."; exit 1; }
done

# --no-cpu-throttling: a check carries on after its request has been answered, so the CPU must stay on.
# --execution-environment gen2: Google recommends it for work that needs a lot of CPU, which reading photos does.
# --max-instances 1: agent/store.py locks edits inside one server, and it also puts a ceiling on the cost.
gcloud run deploy arzicheck --source . --region "$REGION" --allow-unauthenticated \
  --cpu 2 --memory 2Gi --max-instances 1 --no-cpu-throttling --timeout 300 --execution-environment gen2 \
  --set-env-vars LLM_BASE_URL=https://api.groq.com/openai/v1,LLM_MODEL=openai/gpt-oss-120b \
  --set-secrets "$SECRETS"

# The app deletes old applications itself, but it sleeps when nobody visits. This wakes it every night, just after the date changes.
gcloud scheduler jobs describe arzicheck-nightly --location "$REGION" >/dev/null 2>&1 ||
  gcloud scheduler jobs create http arzicheck-nightly --location "$REGION" --schedule "5 0 * * *" --time-zone Asia/Kolkata \
    --uri "$URL/health" --http-method GET --attempt-deadline 60s

curl -sf "$URL/health" >/dev/null && echo "ArziCheck is online at $URL"
