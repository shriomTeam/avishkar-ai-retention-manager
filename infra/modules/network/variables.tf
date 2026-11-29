variable "project_id" {
  type = string
}

variable "name" {
  description = "Name prefix, for example retention-dev."
  type        = string
}

variable "region" {
  type = string
}

variable "subnet_cidr" {
  type    = string
  default = "10.20.0.0/24"
}
