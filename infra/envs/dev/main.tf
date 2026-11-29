# Dev environment. A new environment is a copy of this folder with its own backend prefix and tfvars.
module "stack" {
  source = "../../modules/stack"

  env            = "dev"
  project_id     = var.project_id
  project_number = var.project_number
  region         = var.region

  google_client_id      = var.google_client_id
  platform_admin_emails = var.platform_admin_emails
  extra_allowed_origins = var.extra_allowed_origins
  sms_provider          = var.sms_provider
  email_provider        = var.email_provider
  sendgrid_from_email   = var.sendgrid_from_email

  twilio_account_sid          = var.twilio_account_sid
  twilio_auth_token           = var.twilio_auth_token
  sendgrid_api_key            = var.sendgrid_api_key
  sendgrid_webhook_public_key = var.sendgrid_webhook_public_key

  # Smallest sizes. Dev only: no backups, no deletion protection, tiny database.
  sql_tier                = "db-f1-micro"
  sql_backups_enabled     = false
  sql_deletion_protection = false
  api_max_instances       = 2
  worker_max_instances    = 2
  web_max_instances       = 2
}
