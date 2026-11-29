output "emails" {
  value = { for k, sa in google_service_account.this : k => sa.email }
}

output "members" {
  description = "IAM member strings, for example serviceAccount:EMAIL."
  value       = { for k, sa in google_service_account.this : k => sa.member }
}

output "ids" {
  value = { for k, sa in google_service_account.this : k => sa.id }
}
