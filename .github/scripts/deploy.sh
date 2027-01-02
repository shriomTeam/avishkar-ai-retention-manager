#!/usr/bin/env bash
# Rolls one cell out to the images of commit SHA, which are already in the cell's registry.
# Needs PROJECT, REGION, PREFIX, SHA. MIGRATE=false for a rollback: an old version never touches the database.
# REDEPLOY (an id) forces new revisions when the images do not change, so that services read new secret values.
set -euo pipefail

: "${PROJECT:?}" "${REGION:?}" "${PREFIX:?}" "${SHA:?}"
base="${REGION}-docker.pkg.dev/${PROJECT}/${PREFIX}-docker"
at=(--region "$REGION" --project "$PROJECT")
fresh=()
[ -z "${REDEPLOY:-}" ] || fresh=(--update-env-vars "REDEPLOY=${REDEPLOY}")

if [ "${MIGRATE:-true}" = "true" ]; then
  gcloud run jobs update "${PREFIX}-migrate" "${at[@]}" --image "${base}/api:${SHA}" --quiet
  gcloud run jobs execute "${PREFIX}-migrate" "${at[@]}" --wait
fi

for svc in worker api; do
  gcloud run services update "${PREFIX}-${svc}" "${at[@]}" --image "${base}/api:${SHA}" "${fresh[@]}" --quiet
done
for job in sync rules; do
  gcloud run jobs update "${PREFIX}-${job}" "${at[@]}" --image "${base}/api:${SHA}" --quiet
done
gcloud run services update "${PREFIX}-web" "${at[@]}" --image "${base}/web:${SHA}" "${fresh[@]}" --quiet

if [ "${MIGRATE:-true}" = "true" ]; then
  # The old version keeps serving for a few minutes after the migration and can still write a patient's name into
  # the activity log. Wait for it to finish, then clean those entries. The rules job is reused with another JOB.
  sleep 180
  gcloud run jobs execute "${PREFIX}-rules" "${at[@]}" --update-env-vars JOB=scrub-log-names --wait
fi

url() { gcloud run services describe "$1" "${at[@]}" --format='value(status.url)'; }
check() { curl --fail --silent --show-error --retry 5 --retry-delay 5 --retry-all-errors "$@"; }

# The web app passes /api/version on to the API, so this checks both, and that the new code is the one running.
web=$(url "${PREFIX}-web")
check -o /dev/null "${web}/login"
answer=$(check "${web}/api/version")
echo "$answer"
echo "$answer" | jq -e --arg sha "$SHA" '.commit == $sha' >/dev/null

gcloud run services update "${PREFIX}-monitor" "${at[@]}" --image "${base}/monitor:${SHA}" "${fresh[@]}" --quiet
check "$(url "${PREFIX}-monitor")/health"
echo
