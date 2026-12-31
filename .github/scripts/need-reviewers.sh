#!/usr/bin/env bash
# need-reviewers.sh ENVIRONMENT. GitHub makes a missing Environment by itself, with no protection, and the approval
# job would then pass without asking anyone. Stop instead.
set -euo pipefail

count=$(gh api "repos/${GITHUB_REPOSITORY}/environments/${1:?environment}" \
  --jq '[.protection_rules[]? | select(.type == "required_reviewers") | .reviewers[]] | length' || echo 0)
if ! [[ "$count" =~ ^[1-9][0-9]*$ ]]; then
  echo "::error::The GitHub Environment '$1' has no required reviewer. Add one (infra/README.md, Releases)."
  exit 1
fi
echo "Approved: '$1' has required reviewers."
