locals {
  run_api = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs"
}

# Start a Cloud Run Job on a schedule.
resource "google_cloud_scheduler_job" "run_job" {
  for_each    = var.job_schedules
  project     = var.project_id
  region      = var.region
  name        = "${var.prefix}-${each.key}"
  description = "Run Cloud Run Job ${each.value.job_name}"
  schedule    = each.value.cron
  time_zone   = var.time_zone

  retry_config {
    retry_count = 1
  }

  http_target {
    http_method = "POST"
    uri         = "${local.run_api}/${each.value.job_name}:run"
    body        = base64encode("{}")
    headers     = { "Content-Type" = "application/json" }

    oauth_token {
      service_account_email = var.scheduler_service_account_email
      scope                 = "https://www.googleapis.com/auth/cloud-platform"
    }
  }
}

# Call a private worker endpoint on a schedule (OIDC).
resource "google_cloud_scheduler_job" "call_worker" {
  for_each    = var.worker_schedules
  project     = var.project_id
  region      = var.region
  name        = "${var.prefix}-${each.key}"
  description = "POST ${each.value.path} on the worker"
  schedule    = each.value.cron
  time_zone   = var.time_zone

  retry_config {
    retry_count = 1
  }

  http_target {
    http_method = "POST"
    uri         = "${var.worker_url}${each.value.path}"
    body        = base64encode("{}")
    headers     = { "Content-Type" = "application/json" }

    oidc_token {
      service_account_email = var.scheduler_service_account_email
      audience              = var.worker_url
    }
  }
}
