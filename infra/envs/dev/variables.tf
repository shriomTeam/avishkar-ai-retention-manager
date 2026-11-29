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
