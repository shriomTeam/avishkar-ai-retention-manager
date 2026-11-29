output "secret_ids" {
  description = "Map of short name to full secret id, for example session-secret to projects/P/secrets/retention-dev-session-secret."
  value = merge(
    { for k, s in google_secret_manager_secret.generated : k => s.secret_id },
    { for k, s in google_secret_manager_secret.external : k => s.secret_id },
  )
}
