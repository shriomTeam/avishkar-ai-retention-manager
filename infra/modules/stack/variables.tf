variable "project_id" {
  type = string
}

variable "project_number" {
  description = "Needed for the predictable Cloud Run URL form https://NAME-PROJECTNUMBER.REGION.run.app."
  type        = string
}

variable "region" {
  type = string
}

variable "env" {
  description = "Environment name. All resources are named retention-ENV-*."
  type        = string
}

variable "labels" {
  type    = map(string)
  default = {}
}

# ---- sign-in ----
variable "google_client_id" {
  description = "OAuth client id for Google sign-in. Empty until you create it."
  type        = string
  default     = ""
}

variable "platform_admin_emails" {
  description = "Google emails that may open /admin to create clinics. Not clinic staff."
  type        = list(string)
  default     = []
}

variable "extra_allowed_origins" {
  description = "More browser origins allowed to call the API, for example a custom domain."
  type        = list(string)
  default     = []
}

# ---- observability ----
variable "monitor_allowed_emails" {
  description = "Google emails that may open the monitor dashboard. Empty means platform_admin_emails."
  type        = list(string)
  default     = []
}

variable "alert_emails" {
  description = "Who gets monitor alerts by email."
  type        = list(string)
  default     = []
}

variable "slack_webhook_url" {
  type      = string
  default   = ""
  sensitive = true
}

# ---- AI ----
variable "gemini_model" {
  type    = string
  default = "gemini-3.1-flash-lite"
}

variable "gemini_location" {
  description = "Vertex AI location for Gemini. \"us\" keeps processing in the United States; \"global\" does not. No patient data is sent to Gemini."
  type        = string
  default     = "us"
}

# ---- outreach ----
variable "sms_provider" {
  description = "mock or twilio. Set twilio after you add the Twilio secrets."
  type        = string
  default     = "mock"

  validation {
    condition     = contains(["mock", "twilio"], var.sms_provider)
    error_message = "sms_provider must be mock or twilio."
  }
}

variable "whatsapp_provider" {
  description = "mock or twilio. Uses the same Twilio secrets as SMS."
  type        = string
  default     = "mock"

  validation {
    condition     = contains(["mock", "twilio"], var.whatsapp_provider)
    error_message = "whatsapp_provider must be mock or twilio."
  }
}

variable "email_provider" {
  description = "mock or sendgrid. Set sendgrid after you add the SendGrid secret."
  type        = string
  default     = "mock"

  validation {
    condition     = contains(["mock", "sendgrid"], var.email_provider)
    error_message = "email_provider must be mock or sendgrid."
  }
}

variable "sendgrid_from_email" {
  type    = string
  default = "noreply@example.com"
}

# ---- sizes: smallest by default ----
variable "sql_tier" {
  type    = string
  default = "db-f1-micro"
}

variable "sql_deletion_protection" {
  type    = bool
  default = false
}

variable "sql_backups_enabled" {
  type    = bool
  default = false
}

variable "api_max_instances" {
  type    = number
  default = 2
}

variable "worker_max_instances" {
  type    = number
  default = 2
}

variable "web_max_instances" {
  type    = number
  default = 2
}

# ---- schedules ----
variable "schedule_time_zone" {
  type    = string
  default = "America/Phoenix"
}

variable "sync_cron" {
  description = "Nightly PMS sync."
  type        = string
  default     = "0 2 * * *"
}

variable "rules_cron" {
  description = "Daily rules run, after the sync, before staff start work."
  type        = string
  default     = "30 6 * * *"
}

# ---- Provider credentials. They come from GitHub secrets (TF_VAR_*) and are stored in Secret Manager. ----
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

# ---- Connect WhatsApp (Meta Embedded Signup). Empty values leave the Connect card saying "not available yet". ----
variable "meta_app_id" {
  type    = string
  default = ""
}

variable "meta_es_config_id" {
  description = "The Embedded Signup configuration id from the Meta app (Facebook Login for Business)."
  type        = string
  default     = ""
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
  description = "GitHub secret META_APP_SECRET. Signs every webhook Meta sends and exchanges the signup code."
  type        = string
  default     = ""
  sensitive   = true
}

variable "meta_webhook_verify_token" {
  description = "GitHub secret META_WEBHOOK_VERIFY_TOKEN. A long random string; the same value goes in the Meta app's webhook settings."
  type        = string
  default     = ""
  sensitive   = true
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

# ---------------- Region (data residency) ----------------
# A "cell" is one full copy of the app in one region. The defaults describe the US cell, so it does not change.

variable "data_region" {
  description = "Whose data this cell holds: us or eu."
  type        = string
  default     = "us"
  validation {
    condition     = contains(["us", "eu"], var.data_region)
    error_message = "data_region must be us or eu."
  }
}

variable "name_suffix" {
  description = "Added to every resource name, for example -eu. Cells share one project, so names must differ."
  type        = string
  default     = ""
}

variable "tasks_region" {
  description = "Region of the Cloud Tasks queues. Empty means region. europe-west9 has no Cloud Tasks."
  type        = string
  default     = ""
}

variable "web_domain" {
  description = "Custom domain of the web app, without https://. Empty means the run.app address."
  type        = string
  default     = ""
}

variable "other_region_url" {
  description = "Web address of the other region, linked from the sign-in page. Empty hides the link."
  type        = string
  default     = ""
}

variable "secret_location" {
  description = "Keep secrets in this one region. Empty means Google chooses. Changing it REPLACES the secrets."
  type        = string
  default     = ""
}

variable "sql_backup_location" {
  description = "Where database backups are kept. Empty means the Google default."
  type        = string
  default     = ""
}

variable "regional_logs" {
  description = "Keep this cell's logs in var.region: its own log bucket, and excluded from the _Default bucket."
  type        = bool
  default     = false
}

variable "load_balancer" {
  description = "Serve web_domain through a regional load balancer (europe-west9 has no Cloud Run domain mapping)."
  type        = bool
  default     = false
}
