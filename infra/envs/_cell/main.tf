# One cell: a full copy of the app for one environment in one region. Every cell folder (dev/us, dev/eu, prod/us,
# prod/eu) links to this file, so they cannot drift apart. A cell differs only in its versions.tf (state) and tfvars.
module "stack" {
  source = "../../../modules/stack"

  env            = var.env
  project_id     = var.project_id
  project_number = var.project_number
  region         = var.region

  data_region         = var.data_region
  name_suffix         = var.name_suffix
  tasks_region        = var.tasks_region
  gemini_location     = var.gemini_location
  web_domain          = var.web_domain
  other_region_url    = var.other_region_url
  secret_location     = var.secret_location
  sql_backup_location = var.sql_backup_location
  regional_logs       = var.regional_logs
  load_balancer       = var.load_balancer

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
  whatsapp_coexistence      = var.whatsapp_coexistence
  meta_app_secret           = var.meta_app_secret
  meta_webhook_verify_token = var.meta_webhook_verify_token

  # Backups and deletion protection everywhere: every cell may hold real patient data (HIPAA requires a backup and
  # recovery plan). To delete a database on purpose, set sql_deletion_protection = false first.
  sql_tier                = var.sql_tier
  sql_backups_enabled     = true
  sql_deletion_protection = true
  api_max_instances       = var.max_instances
  worker_max_instances    = var.max_instances
  web_max_instances       = var.max_instances
}
