variable "project_id" {
  type = string
}

variable "region" {
  type = string
}

variable "prefix" {
  description = "Name prefix, for example retention-prod-eu."
  type        = string
}

variable "network_id" {
  type = string
}

variable "service" {
  description = "Name of the Cloud Run service to serve."
  type        = string
}

variable "domain" {
  type = string
}

variable "proxy_cidr" {
  description = "Range for the load balancer's own proxies. Must not overlap another subnet of the VPC."
  type        = string
  default     = "10.21.0.0/23"
}
