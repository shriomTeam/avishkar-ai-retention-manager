variable "project_id" {
  type = string
}

variable "region" {
  type = string
}

variable "name" {
  description = "Instance name, for example retention-dev-pg."
  type        = string
}

variable "tier" {
  description = "Smallest shared-core tier by default."
  type        = string
  default     = "db-f1-micro"
}

variable "disk_size_gb" {
  type    = number
  default = 10
}

variable "database_name" {
  type    = string
  default = "retention"
}

variable "user_name" {
  type    = string
  default = "retention"
}

variable "backups_enabled" {
  type    = bool
  default = false
}

variable "deletion_protection" {
  type    = bool
  default = false
}

variable "labels" {
  type    = map(string)
  default = {}
}

variable "network_id" {
  description = "VPC network id. The instance gets a private IP in it."
  type        = string
}

variable "private_connection_id" {
  description = "Id of the private services connection. Used only to wait for it."
  type        = string
}

variable "backup_location" {
  description = "Where backups are kept. Empty means the Google default."
  type        = string
  default     = ""
}
