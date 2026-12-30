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
  whatsapp_provider     = var.whatsapp_provider
  email_provider        = var.email_provider
  sendgrid_from_email   = var.sendgrid_from_email

  monitor_allowed_emails = var.monitor_allowed_emails
  alert_emails           = var.alert_emails
  slack_webhook_url      = var.slack_webhook_url

  twilio_account_sid          = var.twilio_account_sid
  mfa_required                = var.mfa_required
  identity_api_key            = var.identity_api_key
  twilio_auth_token           = var.twilio_auth_token
  sendgrid_api_key            = var.sendgrid_api_key
  sendgrid_webhook_public_key = var.sendgrid_webhook_public_key

  meta_app_id               = var.meta_app_id
  meta_es_config_id         = var.meta_es_config_id
  meta_graph_version        = var.meta_graph_version
  meta_app_secret           = var.meta_app_secret
  meta_webhook_verify_token = var.meta_webhook_verify_token

  # Smallest sizes, but with backups and deletion protection: this environment can hold real patient data (HIPAA
  # requires a backup and recovery plan). To delete the database on purpose, set sql_deletion_protection = false first.
  sql_tier                = "db-f1-micro"
  sql_backups_enabled     = true
  sql_deletion_protection = true
  api_max_instances       = 2
  worker_max_instances    = 2
  web_max_instances       = 2
}
