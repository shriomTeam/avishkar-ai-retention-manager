variable "project_id" {
  type = string
}

variable "prefix" {
  description = "Name prefix, for example retention-dev."
  type        = string
}

variable "database_url" {
  type      = string
  sensitive = true
}

variable "labels" {
  type    = map(string)
  default = {}
}

variable "external_values" {
  description = "Secret values from outside Terraform, by short name. Empty means not set yet."
  type        = map(string)
  sensitive   = true
}
