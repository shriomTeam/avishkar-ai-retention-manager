variable "project_id" {
  type = string
}

variable "project_number" {
  type = string
}

variable "region" {
  type = string
}

variable "google_client_id" {
  type    = string
  default = ""
}

variable "sms_provider" {
  type    = string
  default = "mock"
}

variable "whatsapp_provider" {
  type    = string
  default = "mock"
}

variable "email_provider" {
  type    = string
  default = "mock"
}

variable "sendgrid_from_email" {
  type    = string
  default = "noreply@example.com"
}

variable "extra_allowed_origins" {
  type    = list(string)
  default = []
}

variable "platform_admin_emails" {
  description = "Google emails that may open /admin."
  type        = list(string)
  default     = []
}

# Set by the GitHub workflow from GitHub secrets (TF_VAR_*). Never put values in tfvars.
variable "twilio_account_sid" {
  type      = string
  default   = ""
  sensitive = true
}

variable "twilio_auth_token" {
  type      = string
  default   = ""
  sensitive = true
}

variable "sendgrid_api_key" {
  type      = string
  default   = ""
  sensitive = true
}

variable "sendgrid_webhook_public_key" {
  type      = string
  default   = ""
  sensitive = true
}

# Connect WhatsApp. The id, config id and version are plain GitHub variables; the other two are GitHub secrets.
variable "meta_app_id" {
  type    = string
  default = ""
}

variable "meta_es_config_id" {
  type    = string
  default = ""
}

variable "whatsapp_coexistence" {
  description = "Lets a clinic keep its number in the WhatsApp Business app. Set per environment."
  type        = bool
  default     = false
}

variable "meta_graph_version" {
  type    = string
  default = "v27.0"
}

variable "meta_app_secret" {
  type      = string
  default   = ""
  sensitive = true
}

variable "meta_webhook_verify_token" {
  type      = string
  default   = ""
  sensitive = true
}

variable "monitor_allowed_emails" {
  description = "Google emails that may open the monitor. Empty means platform_admin_emails."
  type        = list(string)
  default     = []
}

variable "alert_emails" {
  description = "Who gets monitor alerts by email."
  type        = list(string)
  default     = []
}

# Set by the GitHub workflow from the GitHub secret SLACK_WEBHOOK_URL.
variable "slack_webhook_url" {
  type      = string
  default   = ""
  sensitive = true
}

variable "mfa_required" {
  description = "Ask for an authenticator-app code after Google sign-in. Needs the Google provider in Identity Platform and identity_api_key."
  type        = bool
  default     = false
}

variable "identity_api_key" {
  description = "API key for the Identity Toolkit API (GitHub secret IDENTITY_API_KEY)."
  type        = string
  default     = ""
  sensitive   = true
}

# ---------------- Which cell this is ----------------

variable "env" {
  description = "dev or prod."
  type        = string
}

variable "data_region" {
  type    = string
  default = "us"
}

variable "name_suffix" {
  type    = string
  default = ""
}

variable "tasks_region" {
  type    = string
  default = ""
}

variable "gemini_location" {
  type    = string
  default = "us"
}

variable "web_domain" {
  type    = string
  default = ""
}

variable "other_region_url" {
  type    = string
  default = ""
}

variable "secret_location" {
  type    = string
  default = ""
}

variable "sql_backup_location" {
  type    = string
  default = ""
}

variable "regional_logs" {
  type    = bool
  default = false
}

variable "load_balancer" {
  type    = bool
  default = false
}

variable "sql_tier" {
  type    = string
  default = "db-f1-micro"
}

variable "max_instances" {
  type    = number
  default = 2
}
