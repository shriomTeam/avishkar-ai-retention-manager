variable "project_id" {
  type = string
}

variable "region" {
  type = string
}

variable "prefix" {
  type = string
}

variable "time_zone" {
  type    = string
  default = "America/Phoenix"
}

variable "scheduler_service_account_email" {
  type = string
}

variable "worker_url" {
  description = "URL of the private worker service. Also used as the OIDC audience."
  type        = string
}

variable "job_schedules" {
  description = "Schedule key to Cloud Run Job name and cron."
  type = map(object({
    job_name = string
    cron     = string
  }))
  default = {}
}

variable "worker_schedules" {
  description = "Schedule key to worker path and cron."
  type = map(object({
    path = string
    cron = string
  }))
  default = {}
}
