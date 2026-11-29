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
  description = "Initial image. CI/CD replaces it; Terraform ignores later changes."
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "service_account_email" {
  type = string
}

variable "port" {
  type    = number
  default = 8080
}

variable "cpu" {
  type    = string
  default = "1"
}

variable "memory" {
  type    = string
  default = "512Mi"
}

variable "min_instances" {
  type    = number
  default = 0
}

variable "max_instances" {
  type    = number
  default = 2
}

variable "concurrency" {
  type    = number
  default = 20
}

variable "timeout_seconds" {
  type    = number
  default = 300
}

variable "env" {
  description = "Plain environment variables."
  type        = map(string)
  default     = {}
}

variable "secret_env" {
  description = "Environment variable name to Secret Manager secret id. Latest version is used."
  type        = map(string)
  default     = {}
}

variable "vpc" {
  description = "Network and subnet for Direct VPC egress, or null."
  type = object({
    network = string
    subnet  = string
  })
  default = null
}

variable "public" {
  description = "Allow unauthenticated calls (IAM allUsers)."
  type        = bool
  default     = false
}

variable "invoker_members" {
  description = "IAM members that may call a private service, keyed by a fixed label (keys must be known at plan time)."
  type        = map(string)
  default     = {}
}

variable "labels" {
  type    = map(string)
  default = {}
}
