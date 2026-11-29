variable "project_id" {
  type = string
}

variable "region" {
  type = string
}

variable "prefix" {
  type = string
}

variable "queues" {
  description = "Queue key to limits. The queue name is PREFIX-KEY."
  type = map(object({
    max_dispatches_per_second = number
    max_concurrent_dispatches = number
    max_attempts              = number
  }))
}

variable "enqueuer_members" {
  description = "IAM members that may create tasks, keyed by a fixed label, for example api = serviceAccount:EMAIL."
  type        = map(string)
}
