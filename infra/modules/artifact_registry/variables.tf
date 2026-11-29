variable "project_id" {
  type = string
}

variable "region" {
  type = string
}

variable "name" {
  description = "Repository id, for example retention-dev-docker."
  type        = string
}

variable "labels" {
  type    = map(string)
  default = {}
}
