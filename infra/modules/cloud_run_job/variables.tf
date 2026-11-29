variable "project_id" {
  type = string
}

variable "region" {
  type = string
}

variable "name" {
  type = string
}

variable "image" {
  type    = string
  default = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "command" {
  description = "Override the image entrypoint, or null to keep it."
  type        = list(string)
  default     = null
}

variable "args" {
  type    = list(string)
  default = null
}

variable "service_account_email" {
  type = string
}

variable "cpu" {
  type    = string
  default = "1"
}

variable "memory" {
  type    = string
  default = "512Mi"
}

variable "max_retries" {
  type    = number
  default = 1
}

variable "timeout_seconds" {
  description = "A first sync of a large clinic is slow because Zenoti allows 60 calls a minute."
  type        = number
  default     = 3600
}

variable "env" {
  type    = map(string)
  default = {}
}

variable "secret_env" {
  type    = map(string)
  default = {}
}

variable "vpc" {
  description = "Network and subnet for Direct VPC egress, or null."
  type = object({
    network = string
    subnet  = string
  })
  default = null
}

variable "labels" {
  type    = map(string)
  default = {}
}
