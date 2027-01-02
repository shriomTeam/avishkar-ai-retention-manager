# Reads "terraform show -json PLAN" and lists what the plan may not do: every delete or replacement, one address per
# line. The one exception is replacing a secret version, which is how a changed secret value reaches Secret Manager.
# Deleting a version with nothing to take its place is still listed.
.resource_changes[]?
| .change.actions as $actions
| select($actions | index("delete"))
| select((.type == "google_secret_manager_secret_version" and ($actions | index("create") != null)) | not)
| .address
