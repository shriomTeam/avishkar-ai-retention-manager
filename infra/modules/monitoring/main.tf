# The monitor: its own Cloud Run service, fed by Cloud Logging through Pub/Sub. Code: apps/monitor.
#
#   app logs -> log sink (filter) -> Pub/Sub -> POST /events
#   Cloud Scheduler, every minute ---------->  POST /check
#   Google uptime check -------------------->  GET /health   (watches the monitor)

locals {
  name = "${var.prefix}-monitor"
  # Predictable Cloud Run URL: the service needs its own address to check the tokens sent to it.
  host = "${local.name}-${var.project_number}.${var.region}.run.app"
  url  = "https://${local.host}"

  apis = ["pubsub.googleapis.com", "logging.googleapis.com", "monitoring.googleapis.com"]

  secrets = {
    DATABASE_URL      = var.database_secret_id
    SESSION_SECRET    = google_secret_manager_secret.session.secret_id
    SLACK_WEBHOOK_URL = google_secret_manager_secret.slack.secret_id
    SENDGRID_API_KEY  = var.sendgrid_secret_id
    IDENTITY_API_KEY  = var.identity_secret_id
  }

  # Only what the monitor needs leaves Cloud Logging: the app's own events, web server errors and container crashes.
  # The monitor's own logs are not in this list, so it cannot feed itself.
  log_filter = <<-EOT
    resource.type=("cloud_run_revision" OR "cloud_run_job")
    AND (resource.labels.service_name=(${join(" OR ", [for n in values(var.service_names) : "\"${n}\""])})
      OR resource.labels.job_name=(${join(" OR ", [for n in var.job_names : "\"${n}\""])}))
    AND ((jsonPayload.app="retention" AND jsonPayload.event:*)
      OR (resource.labels.service_name="${var.service_names["web"]}" AND httpRequest.status>=500)
      OR (log_id("run.googleapis.com/varlog/system") AND severity>=ERROR))
  EOT
}

resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

resource "google_service_account" "monitor" {
  project      = var.project_id
  account_id   = local.name
  display_name = "Retention monitor (Cloud Run service)"
}

resource "google_service_account" "push" {
  project      = var.project_id
  account_id   = "${var.prefix}-push"
  display_name = "Pub/Sub identity that sends log events to the monitor"
}

# ---------------- Secrets ----------------

resource "random_password" "session" {
  length  = 48
  special = false
}

resource "google_secret_manager_secret" "session" {
  project   = var.project_id
  secret_id = "${var.prefix}-monitor-session-secret"
  labels    = var.labels
  replication {
    dynamic "auto" {
      for_each = var.secret_location == "" ? [1] : []
      content {}
    }
    dynamic "user_managed" {
      for_each = var.secret_location == "" ? [] : [var.secret_location]
      content {
        replicas {
          location = user_managed.value
        }
      }
    }
  }
}

resource "google_secret_manager_secret_version" "session" {
  secret      = google_secret_manager_secret.session.id
  secret_data = random_password.session.result
}

resource "google_secret_manager_secret" "slack" {
  project   = var.project_id
  secret_id = "${var.prefix}-slack-webhook-url"
  labels    = var.labels
  replication {
    dynamic "auto" {
      for_each = var.secret_location == "" ? [1] : []
      content {}
    }
    dynamic "user_managed" {
      for_each = var.secret_location == "" ? [] : [var.secret_location]
      content {
        replicas {
          location = user_managed.value
        }
      }
    }
  }
}

resource "google_secret_manager_secret_version" "slack" {
  secret      = google_secret_manager_secret.slack.id
  secret_data = var.slack_webhook_url == "" ? "unset" : var.slack_webhook_url
}

resource "google_secret_manager_secret_iam_member" "monitor" {
  for_each  = toset(["DATABASE_URL", "SESSION_SECRET", "SLACK_WEBHOOK_URL", "SENDGRID_API_KEY", "IDENTITY_API_KEY"])
  project   = var.project_id
  secret_id = local.secrets[each.value]
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.monitor.member
}

# ---------------- Service ----------------

module "service" {
  source                = "../cloud_run_service"
  project_id            = var.project_id
  region                = var.region
  name                  = local.name
  service_account_email = google_service_account.monitor.email
  vpc                   = var.vpc
  max_instances         = 1
  labels                = var.labels
  # Open at the IAM layer so people can reach the sign-in page. The app checks every request itself:
  # an allow-listed Google account for the dashboard, a Google-signed token for /events and /check.
  public = true

  env = {
    ENV                       = var.env
    CELL                      = var.cell
    AUTH_MODE                 = "google"
    GOOGLE_CLIENT_ID          = var.google_client_id
    MFA_REQUIRED              = tostring(var.mfa_required)
    ALLOWED_EMAILS            = join(",", var.allowed_emails)
    COOKIE_SECURE             = "true"
    PUSH_AUDIENCE             = local.url
    PUSH_SERVICE_ACCOUNT      = google_service_account.push.email
    SCHEDULER_SERVICE_ACCOUNT = var.scheduler_service_account_email
    API_URL                   = var.api_url
    WEB_URL                   = var.web_url
    WORKER_URL                = var.worker_url
    GCP_PROJECT               = var.project_id
    QUEUE_NAMES               = join(",", var.queue_names)
    ALERT_EMAILS              = join(",", var.alert_emails)
    SENDGRID_FROM_EMAIL       = var.sendgrid_from_email
    PUBLIC_URL                = local.url
  }
  secret_env = local.secrets

  depends_on = [
    google_project_service.apis,
    google_secret_manager_secret_iam_member.monitor,
    google_secret_manager_secret_version.session,
    google_secret_manager_secret_version.slack,
  ]
}

# ---------------- IAM ----------------

resource "google_project_iam_member" "cloudsql_client" {
  project = var.project_id
  role    = "roles/cloudsql.client"
  member  = google_service_account.monitor.member

  condition {
    title      = "${var.prefix}-instance-only"
    expression = "resource.type == 'sqladmin.googleapis.com/Instance' && resource.name == 'projects/${var.project_id}/instances/${var.sql_instance_name}'"
  }
}

# Queue depth comes from Cloud Monitoring. This role cannot be limited to our queues.
resource "google_project_iam_member" "metrics_viewer" {
  project = var.project_id
  role    = "roles/monitoring.viewer"
  member  = google_service_account.monitor.member
}

# The health check calls the private worker.
resource "google_cloud_run_v2_service_iam_member" "monitor_checks_worker" {
  project  = var.project_id
  location = var.region
  name     = var.service_names["worker"]
  role     = "roles/run.invoker"
  member   = google_service_account.monitor.member
}

# ---------------- Logs -> Pub/Sub -> monitor ----------------

resource "google_pubsub_topic" "events" {
  project = var.project_id
  name    = "${var.prefix}-monitor-events"
  labels  = var.labels
  # Stored messages stay in the region when the cell has one for its secrets.
  dynamic "message_storage_policy" {
    for_each = var.secret_location == "" ? [] : [var.secret_location]
    content {
      allowed_persistence_regions = [message_storage_policy.value]
    }
  }
  depends_on = [google_project_service.apis]
}

resource "google_logging_project_sink" "events" {
  project                = var.project_id
  name                   = "${var.prefix}-monitor-events"
  destination            = "pubsub.googleapis.com/${google_pubsub_topic.events.id}"
  filter                 = local.log_filter
  unique_writer_identity = true
}

resource "google_pubsub_topic_iam_member" "sink_publishes" {
  project = var.project_id
  topic   = google_pubsub_topic.events.name
  role    = "roles/pubsub.publisher"
  member  = google_logging_project_sink.events.writer_identity
}

resource "google_pubsub_subscription" "events" {
  project                    = var.project_id
  name                       = "${var.prefix}-monitor-push"
  topic                      = google_pubsub_topic.events.id
  labels                     = var.labels
  ack_deadline_seconds       = 30
  message_retention_duration = "86400s" # events wait up to a day if the monitor is down

  push_config {
    push_endpoint = "${local.url}/events"
    oidc_token {
      service_account_email = google_service_account.push.email
      audience              = local.url
    }
  }

  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "600s"
  }

  expiration_policy {
    ttl = "" # never delete the subscription for being quiet
  }
}

# ---------------- Every minute ----------------

resource "google_cloud_scheduler_job" "check" {
  project     = var.project_id
  region      = var.region
  name        = "${var.prefix}-monitor-check"
  description = "POST /check on the monitor"
  schedule    = "* * * * *"
  time_zone   = "Etc/UTC"

  http_target {
    http_method = "POST"
    uri         = "${local.url}/check"
    oidc_token {
      service_account_email = var.scheduler_service_account_email
      audience              = local.url
    }
  }
  depends_on = [google_project_service.apis]
}

# ---------------- Who watches the monitor ----------------

resource "google_monitoring_uptime_check_config" "monitor" {
  project      = var.project_id
  display_name = "${local.name} is up"
  period       = "300s"
  timeout      = "10s"

  http_check {
    path         = "/health"
    port         = 443
    use_ssl      = true
    validate_ssl = true
  }

  monitored_resource {
    type = "uptime_url"
    labels = {
      project_id = var.project_id
      host       = local.host
    }
  }
  depends_on = [google_project_service.apis]
}

resource "google_monitoring_notification_channel" "email" {
  for_each     = toset(var.alert_emails)
  project      = var.project_id
  display_name = "${local.name}: ${each.value}"
  type         = "email"
  labels       = { email_address = each.value }
  depends_on   = [google_project_service.apis]
}

resource "google_monitoring_alert_policy" "monitor_down" {
  count                 = length(var.alert_emails) > 0 ? 1 : 0
  project               = var.project_id
  display_name          = "${local.name} is down"
  combiner              = "OR"
  notification_channels = [for c in google_monitoring_notification_channel.email : c.id]

  conditions {
    display_name = "Uptime check fails"
    condition_threshold {
      filter          = "metric.type=\"monitoring.googleapis.com/uptime_check/check_passed\" AND resource.type=\"uptime_url\" AND metric.label.check_id=\"${google_monitoring_uptime_check_config.monitor.uptime_check_id}\""
      comparison      = "COMPARISON_GT"
      threshold_value = 1
      duration        = "60s"
      aggregations {
        alignment_period     = "1200s"
        per_series_aligner   = "ALIGN_NEXT_OLDER"
        cross_series_reducer = "REDUCE_COUNT_FALSE"
        group_by_fields      = ["resource.label.host"]
      }
      trigger {
        count = 1
      }
    }
  }
}
