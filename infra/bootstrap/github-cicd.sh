#!/usr/bin/env bash
# One-time setup so GitHub Actions can sign in to Google Cloud without keys. Run it once with your own gcloud login.
# Usage: infra/bootstrap/github-cicd.sh OWNER/NAME [REGION]
# Run it again with europe-west9 before the first EU cell: it also makes the EU bucket for Terraform state.
# It adds a NEW provider to the existing pool and makes a NEW service account. It changes nothing that exists.
set -euo pipefail

REPO="${1:?Usage: $0 OWNER/NAME}"
PROJECT="avishkar-market-intelligence"
REGION="${2:-us-east1}"
POOL="github-pool"
PROVIDER="retention-provider"
SA_ID="retention-dev-cicd"
SA="${SA_ID}@${PROJECT}.iam.gserviceaccount.com"
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"

# 1. Provider: accepts tokens from this one repository only.
gcloud iam workload-identity-pools providers describe "$PROVIDER" --workload-identity-pool="$POOL" --location=global --project="$PROJECT" >/dev/null 2>&1 \
  || gcloud iam workload-identity-pools providers create-oidc "$PROVIDER" \
       --project="$PROJECT" --location=global --workload-identity-pool="$POOL" \
       --issuer-uri="https://token.actions.githubusercontent.com" \
       --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository" \
       --attribute-condition="assertion.repository=='${REPO}'"

# 2. Service account used by plan, apply and deploy.
gcloud iam service-accounts describe "$SA" --project="$PROJECT" >/dev/null 2>&1 \
  || gcloud iam service-accounts create "$SA_ID" --project="$PROJECT" --display-name="Retention Manager CI/CD (Terraform + deploy)"

# 3. Only this repository may act as it.
gcloud iam service-accounts add-iam-policy-binding "$SA" --project="$PROJECT" \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL}/attribute.repository/${REPO}" >/dev/null

# 4. Roles: the same set the existing github-cicd account has, because Terraform creates these resource types.
for role in artifactregistry.admin cloudscheduler.admin cloudsql.admin cloudtasks.admin compute.networkAdmin \
            iam.serviceAccountAdmin iam.serviceAccountUser resourcemanager.projectIamAdmin run.admin \
            secretmanager.admin servicenetworking.networksAdmin serviceusage.serviceUsageAdmin storage.admin \
            pubsub.admin logging.configWriter monitoring.editor \
            compute.loadBalancerAdmin certificatemanager.owner; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:${SA}" --role="roles/${role}" --condition=None >/dev/null
done

# 5. EU cells keep their Terraform state, which holds secrets, in the EU.
if [[ "$REGION" == europe-* ]]; then
  BUCKET="gs://${PROJECT}-tfstate-eu"
  gcloud storage buckets describe "$BUCKET" >/dev/null 2>&1 \
    || gcloud storage buckets create "$BUCKET" --project="$PROJECT" --location="$REGION" \
         --uniform-bucket-level-access --public-access-prevention
  gcloud storage buckets update "$BUCKET" --versioning >/dev/null
fi

echo
echo "Add these GitHub Actions VARIABLES:"
echo "  WIF_PROVIDER = projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL}/providers/${PROVIDER}"
echo "  CICD_SA      = ${SA}"
echo "  PROJECT_ID   = ${PROJECT}"
echo "  REGION       = ${REGION}"
