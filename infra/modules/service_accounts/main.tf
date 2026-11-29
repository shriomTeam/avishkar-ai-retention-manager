locals {
  accounts = {
    api       = "Retention API (Cloud Run service)"
    worker    = "Retention worker (Cloud Tasks and Scheduler target)"
    job       = "Retention jobs (sync and rules Cloud Run Jobs)"
    tasks     = "Cloud Tasks identity that calls the worker"
    scheduler = "Cloud Scheduler identity that starts jobs and calls the worker"
    web       = "Retention web (Next.js Cloud Run service)"
  }
}

resource "google_service_account" "this" {
  for_each     = local.accounts
  project      = var.project_id
  account_id   = "${var.prefix}-${each.key}"
  display_name = each.value
}
