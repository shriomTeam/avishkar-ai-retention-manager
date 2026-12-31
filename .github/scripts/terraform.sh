#!/usr/bin/env bash
# terraform.sh plan|apply DIR. Plans a cell, shows the plan in the run summary and stops if anything would be deleted
# or replaced. "apply" makes a fresh plan and applies exactly that one: a saved plan holds secrets, so it is never
# uploaded between jobs.
set -euo pipefail

action="${1:?plan or apply}"
cd "${2:?cell folder}"

terraform init -input=false
terraform validate
terraform plan -input=false -no-color -lock-timeout=300s -out=tfplan | tee plan.txt
{
  echo "### Terraform ${action}: ${PWD##*/envs/}"
  echo '```'
  grep -vE 'Refreshing state|Reading\.\.\.|Read complete' plan.txt | head -c 900000
  echo '```'
} >> "$GITHUB_STEP_SUMMARY"

gone=$(terraform show -json tfplan | jq -r '.resource_changes[]? | select(.change.actions | index("delete")) | .address')
if [ -n "$gone" ]; then
  echo "::error::The plan deletes or replaces resources. Check it, and apply by hand if it is intended."
  echo "$gone"
  exit 1
fi

if [ "$action" = "apply" ]; then
  terraform apply -input=false -lock-timeout=300s tfplan
fi
