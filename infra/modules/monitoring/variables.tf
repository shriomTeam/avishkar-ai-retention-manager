variable "project_id" {
  type = string
}

variable "project_number" {
  type = string
}

variable "region" {
  type = string
}

variable "prefix" {
  description = "Name prefix, for example retention-dev."
  type        = string
}

variable "env" {
  type = string
}

variable "cell" {
  type        = string
  description = "Name shown in alerts and on the dashboard, for example prod-eu."
}

variable "labels" {
  type    = map(string)
  default = {}
}

variable "vpc" {
  description = "Network and subnet, to reach the private database."
  type = object({
    network = string
    subnet  = string
  })
}

variable "sql_instance_name" {
  type = string
}

variable "database_secret_id" {
  type = string
}

variable "sendgrid_secret_id" {
  type = string
}

variable "sendgrid_from_email" {
  type = string
}

# ---- what is watched ----
variable "api_url" {
  type = string
}

variable "web_url" {
  type = string
}

variable "worker_url" {
  type = string
}

variable "service_names" {
  description = "Cloud Run services whose logs are read. Keys: api, worker, web."
  type        = map(string)
}

variable "job_names" {
  description = "Cloud Run jobs whose logs are read."
  type        = list(string)
}

variable "queue_names" {
  type = list(string)
}

# ---- who ----
variable "google_client_id" {
  type = string
}

variable "allowed_emails" {
  description = "Google emails that may open the dashboard."
  type        = list(string)
}

variable "alert_emails" {
  description = "Who gets alerts by email, also when the monitor itself is down."
  type        = list(string)
  default     = []
}

variable "slack_webhook_url" {
  type      = string
  default   = ""
  sensitive = true
}

variable "scheduler_service_account_email" {
  type = string
}

variable "mfa_required" {
  type    = bool
  default = false
}

variable "identity_secret_id" {
  description = "Secret that holds the Identity Toolkit API key."
  type        = string
}

variable "secret_location" {
  description = "Keep secrets and queued events in this one region. Empty means Google chooses."
  type        = string
  default     = ""
}
