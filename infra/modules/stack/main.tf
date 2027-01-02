locals {
  prefix = "retention-${var.env}${var.name_suffix}"

  tasks_region = var.tasks_region != "" ? var.tasks_region : var.region
  use_lb       = var.load_balancer && var.web_domain != ""

  api_name    = "${local.prefix}-api"
  worker_name = "${local.prefix}-worker"
  web_name    = "${local.prefix}-web"

  sync_job_name    = "${local.prefix}-sync"
  rules_job_name   = "${local.prefix}-rules"
  migrate_job_name = "${local.prefix}-migrate"

  # Predictable Cloud Run URLs. Using them avoids a loop between services that need each other's address.
  api_public_url = "https://${local.api_name}-${var.project_number}.${var.region}.run.app"
  web_public_url = "https://${local.web_name}-${var.project_number}.${var.region}.run.app"
  # The worker also adds tasks (held texts, the reply agent), so it needs its own address. A predictable URL avoids a loop.
  worker_public_url = "https://${local.worker_name}-${var.project_number}.${var.region}.run.app"
  web_base_url      = var.web_domain != "" ? "https://${var.web_domain}" : local.web_public_url
  allowed_origin    = join(",", distinct(concat([local.web_public_url, local.web_base_url], var.extra_allowed_origins)))

  labels = merge({ app = "retention-manager", env = var.env, data_region = var.data_region, managed_by = "terraform" }, var.labels)

  apis = concat(local.base_apis, local.use_lb ? ["certificatemanager.googleapis.com"] : [])

  base_apis = [
    "run.googleapis.com",
    "cloudtasks.googleapis.com",
    "cloudscheduler.googleapis.com",
    "secretmanager.googleapis.com",
    "identitytoolkit.googleapis.com", # two-step sign-in
    "sqladmin.googleapis.com",
    "artifactregistry.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "sts.googleapis.com",
    "aiplatform.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "serviceusage.googleapis.com",
    "compute.googleapis.com",
    "servicenetworking.googleapis.com",
  ]

  # Settings the API, the worker and the jobs share.
  common_env = {
    ENV                   = var.env
    GCP_PROJECT           = var.project_id
    GEMINI_MODEL          = var.gemini_model
    GEMINI_LOCATION       = var.gemini_location
    QUEUE_BACKEND         = "cloudtasks"
    CLOUD_TASKS_LOCATION  = local.tasks_region
    RUN_REGION            = var.region
    REGION                = var.data_region
    OTHER_REGION_URL      = var.other_region_url
    WEB_BASE_URL          = local.web_base_url
    QUEUE_AI              = module.cloud_tasks.queue_names["ai"]
    QUEUE_OUTREACH        = module.cloud_tasks.queue_names["outreach"]
    JOB_SYNC_NAME         = local.sync_job_name
    JOB_RULES_NAME        = local.rules_job_name
    WORKER_URL            = module.worker.uri
    TASKS_SERVICE_ACCOUNT = module.service_accounts.emails["tasks"]
    PUBLIC_BASE_URL       = local.api_public_url
    SMS_PROVIDER          = var.sms_provider
    WHATSAPP_PROVIDER     = var.whatsapp_provider
    EMAIL_PROVIDER        = var.email_provider
    SENDGRID_FROM_EMAIL   = var.sendgrid_from_email
    META_APP_ID           = var.meta_app_id
    META_ES_CONFIG_ID     = var.meta_es_config_id
    META_GRAPH_VERSION    = var.meta_graph_version
    WHATSAPP_COEXISTENCE  = tostring(var.whatsapp_coexistence)
  }

  vpc        = { network = module.network.vpc_id, subnet = module.network.subnet_id }
  secret_ids = module.secrets.secret_ids
  secret_env_all = {
    DATABASE_URL                = local.secret_ids["database-url"]
    SESSION_SECRET              = local.secret_ids["session-secret"]
    SECRETS_KEY                 = local.secret_ids["secrets-key"]
    TWILIO_ACCOUNT_SID          = local.secret_ids["twilio-account-sid"]
    TWILIO_AUTH_TOKEN           = local.secret_ids["twilio-auth-token"]
    SENDGRID_API_KEY            = local.secret_ids["sendgrid-api-key"]
    SENDGRID_WEBHOOK_PUBLIC_KEY = local.secret_ids["sendgrid-webhook-public-key"]
    IDENTITY_API_KEY            = local.secret_ids["identity-api-key"]
    META_APP_SECRET             = local.secret_ids["meta-app-secret"]
    META_WEBHOOK_VERIFY_TOKEN   = local.secret_ids["meta-webhook-verify-token"]
  }
  secret_env_job = {
    DATABASE_URL = local.secret_ids["database-url"]
    SECRETS_KEY  = local.secret_ids["secrets-key"]
  }
}

resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

module "artifact_registry" {
  source     = "../artifact_registry"
  project_id = var.project_id
  region     = var.region
  name       = "${local.prefix}-docker"
  labels     = local.labels
  depends_on = [google_project_service.apis]
}

module "service_accounts" {
  source     = "../service_accounts"
  project_id = var.project_id
  prefix     = local.prefix
  depends_on = [google_project_service.apis]
}

module "network" {
  source     = "../network"
  project_id = var.project_id
  region     = var.region
  name       = local.prefix
  depends_on = [google_project_service.apis]
}

module "cloud_sql" {
  source                = "../cloud_sql"
  network_id            = module.network.vpc_id
  private_connection_id = module.network.private_connection_id
  project_id            = var.project_id
  region                = var.region
  name                  = "${local.prefix}-pg"
  tier                  = var.sql_tier
  backups_enabled       = var.sql_backups_enabled
  deletion_protection   = var.sql_deletion_protection
  backup_location       = var.sql_backup_location
  labels                = local.labels
  depends_on            = [google_project_service.apis]
}

module "secrets" {
  source = "../secrets"
  external_values = {
    "twilio-account-sid"          = var.twilio_account_sid
    "twilio-auth-token"           = var.twilio_auth_token
    "sendgrid-api-key"            = var.sendgrid_api_key
    "sendgrid-webhook-public-key" = var.sendgrid_webhook_public_key
    "identity-api-key"            = var.identity_api_key
    "meta-app-secret"             = var.meta_app_secret
    "meta-webhook-verify-token"   = var.meta_webhook_verify_token
  }
  project_id   = var.project_id
  prefix       = local.prefix
  database_url = module.cloud_sql.database_url
  location     = var.secret_location
  labels       = local.labels
  depends_on   = [google_project_service.apis]
}

module "cloud_tasks" {
  source     = "../cloud_tasks"
  project_id = var.project_id
  region     = local.tasks_region
  prefix     = local.prefix

  queues = {
    # The ai queue prepares cards from approved templates (its name predates them). No AI call is made there.
    ai       = { max_dispatches_per_second = 2, max_concurrent_dispatches = 2, max_attempts = 5 }
    outreach = { max_dispatches_per_second = 1, max_concurrent_dispatches = 2, max_attempts = 8 } # 1 message a second at most
  }
  enqueuer_members = {
    api    = module.service_accounts.members["api"]
    worker = module.service_accounts.members["worker"]
    job    = module.service_accounts.members["job"]
  }
  depends_on = [google_project_service.apis]
}

# ---------------- Cloud Run ----------------

module "worker" {
  source                = "../cloud_run_service"
  project_id            = var.project_id
  region                = var.region
  name                  = local.worker_name
  service_account_email = module.service_accounts.emails["worker"]
  vpc                   = local.vpc
  max_instances         = var.worker_max_instances
  timeout_seconds       = 900
  public                = false
  invoker_members       = { tasks = module.service_accounts.members["tasks"], scheduler = module.service_accounts.members["scheduler"] }
  labels                = local.labels

  env = {
    APP_MODE = "worker"
    ENV      = var.env
    # The worker adds Cloud Tasks tasks too (outbox sweep, held texts, the reply agent). It uses its predictable URL.
    WORKER_URL            = local.worker_public_url
    TASKS_SERVICE_ACCOUNT = module.service_accounts.emails["tasks"]
    GCP_PROJECT           = var.project_id
    GEMINI_MODEL          = var.gemini_model
    GEMINI_LOCATION       = var.gemini_location
    QUEUE_BACKEND         = "cloudtasks"
    CLOUD_TASKS_LOCATION  = local.tasks_region
    RUN_REGION            = var.region
    REGION                = var.data_region
    WEB_BASE_URL          = local.web_base_url
    QUEUE_OUTREACH        = "${local.prefix}-outreach"
    QUEUE_AI              = "${local.prefix}-ai"
    SMS_PROVIDER          = var.sms_provider
    WHATSAPP_PROVIDER     = var.whatsapp_provider
    EMAIL_PROVIDER        = var.email_provider
    SENDGRID_FROM_EMAIL   = var.sendgrid_from_email
    PUBLIC_BASE_URL       = local.api_public_url
    META_APP_ID           = var.meta_app_id # it sends WhatsApp messages and reads Meta's approvals
    META_GRAPH_VERSION    = var.meta_graph_version
  }
  secret_env = local.secret_env_all
  depends_on = [google_project_service.apis, google_secret_manager_secret_iam_member.runtime]
}

module "api" {
  source                = "../cloud_run_service"
  project_id            = var.project_id
  region                = var.region
  name                  = local.api_name
  service_account_email = module.service_accounts.emails["api"]
  vpc                   = local.vpc
  max_instances         = var.api_max_instances
  public                = true
  labels                = local.labels

  env = merge(local.common_env, {
    APP_MODE              = "api"
    AUTH_MODE             = "google"
    GOOGLE_CLIENT_ID      = var.google_client_id
    PLATFORM_ADMIN_EMAILS = join(",", var.platform_admin_emails)
    MFA_REQUIRED          = tostring(var.mfa_required)
    COOKIE_SECURE         = "true"
    ALLOWED_ORIGIN        = local.allowed_origin
  })
  secret_env = local.secret_env_all
  depends_on = [google_project_service.apis, google_secret_manager_secret_iam_member.runtime]
}

module "web" {
  source                = "../cloud_run_service"
  project_id            = var.project_id
  region                = var.region
  name                  = local.web_name
  service_account_email = module.service_accounts.emails["web"]
  max_instances         = var.web_max_instances
  public                = true
  labels                = local.labels

  env        = { API_URL = module.api.uri, REGION = var.data_region }
  depends_on = [google_project_service.apis]
}

# A custom domain without a load balancer: Cloud Run's own mapping (not available in every region, not in Paris).
# The caller must be a verified owner of the domain, and no other service may hold the mapping.
resource "google_cloud_run_domain_mapping" "web" {
  count    = var.web_domain != "" && !var.load_balancer ? 1 : 0
  project  = var.project_id
  location = var.region
  name     = var.web_domain

  metadata {
    namespace = var.project_id
  }

  spec {
    route_name = module.web.name
  }
}

# ---------------- Cloud Run Jobs ----------------

module "sync_job" {
  source                = "../cloud_run_job"
  project_id            = var.project_id
  region                = var.region
  name                  = local.sync_job_name
  service_account_email = module.service_accounts.emails["job"]
  vpc                   = local.vpc
  labels                = local.labels
  env = merge(local.common_env, {
    APP_MODE = "job"
    JOB      = "sync"
  })
  secret_env = local.secret_env_job
  depends_on = [google_project_service.apis, google_secret_manager_secret_iam_member.runtime]
}

module "rules_job" {
  source                = "../cloud_run_job"
  project_id            = var.project_id
  region                = var.region
  name                  = local.rules_job_name
  service_account_email = module.service_accounts.emails["job"]
  vpc                   = local.vpc
  timeout_seconds       = 900
  labels                = local.labels
  env = merge(local.common_env, {
    APP_MODE = "job"
    JOB      = "rules"
  })
  secret_env = local.secret_env_job
  depends_on = [google_project_service.apis, google_secret_manager_secret_iam_member.runtime]
}

# Database migrations. CD runs this job before every deploy.
module "migrate_job" {
  source                = "../cloud_run_job"
  project_id            = var.project_id
  region                = var.region
  name                  = local.migrate_job_name
  service_account_email = module.service_accounts.emails["job"]
  vpc                   = local.vpc
  command               = ["alembic"]
  args                  = ["upgrade", "head"]
  timeout_seconds       = 600
  max_retries           = 0
  labels                = local.labels
  env                   = { ENV = var.env }
  # SECRETS_KEY: a migration that fills the opt-out list must use the same key as the app.
  secret_env = local.secret_env_job
  depends_on = [google_project_service.apis, google_secret_manager_secret_iam_member.runtime]
}

# ---------------- Schedules ----------------

module "scheduler" {
  source                          = "../scheduler"
  project_id                      = var.project_id
  region                          = var.region
  prefix                          = local.prefix
  time_zone                       = var.schedule_time_zone
  scheduler_service_account_email = module.service_accounts.emails["scheduler"]
  worker_url                      = module.worker.uri

  job_schedules = {
    sync  = { job_name = local.sync_job_name, cron = var.sync_cron }
    rules = { job_name = local.rules_job_name, cron = var.rules_cron }
  }
  worker_schedules = {
    # Safety net: approvals are dispatched at once. This picks up anything that failed to enqueue.
    outbox = { path = "/internal/outbox/dispatch", cron = "*/5 * * * *" }
  }
  depends_on = [google_project_service.apis]
}

# ---------------- Observability ----------------

module "monitoring" {
  source         = "../monitoring"
  cell           = "${var.env}-${var.data_region}"
  project_id     = var.project_id
  project_number = var.project_number
  region         = var.region
  prefix         = local.prefix
  env            = var.env
  labels         = local.labels
  vpc            = local.vpc

  sql_instance_name   = "${local.prefix}-pg"
  database_secret_id  = local.secret_ids["database-url"]
  sendgrid_secret_id  = local.secret_ids["sendgrid-api-key"]
  sendgrid_from_email = var.sendgrid_from_email
  secret_location     = var.secret_location

  api_url       = local.api_public_url
  web_url       = local.web_public_url
  worker_url    = local.worker_public_url
  service_names = { api = module.api.name, worker = module.worker.name, web = module.web.name }
  job_names     = [local.sync_job_name, local.rules_job_name, local.migrate_job_name]
  queue_names   = values(module.cloud_tasks.queue_names)

  google_client_id                = var.google_client_id
  mfa_required                    = var.mfa_required
  identity_secret_id              = local.secret_ids["identity-api-key"]
  allowed_emails                  = length(var.monitor_allowed_emails) > 0 ? var.monitor_allowed_emails : var.platform_admin_emails
  alert_emails                    = var.alert_emails
  slack_webhook_url               = var.slack_webhook_url
  scheduler_service_account_email = module.service_accounts.emails["scheduler"]
  depends_on                      = [google_project_service.apis]
}

# ---------------- IAM ----------------

locals {
  runtime_sas = ["api", "worker", "job"]
}

# Cloud SQL access for this instance only (not for other databases in the project).
resource "google_project_iam_member" "cloudsql_client" {
  for_each = toset(local.runtime_sas)
  project  = var.project_id
  role     = "roles/cloudsql.client"
  member   = module.service_accounts.members[each.value]

  condition {
    title      = "${local.prefix}-instance-only"
    expression = "resource.type == 'sqladmin.googleapis.com/Instance' && resource.name == 'projects/${var.project_id}/instances/${local.prefix}-pg'"
  }
}

# Gemini on Vertex AI.
resource "google_project_iam_member" "vertex_user" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = module.service_accounts.members["worker"]
}

# The API also calls Gemini: display translation of messages, "Rewrite with AI" and the brand voice preview.
resource "google_project_iam_member" "vertex_user_api" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = module.service_accounts.members["api"]
}

# Secret access: each runtime account reads only the secrets it needs.
resource "google_secret_manager_secret_iam_member" "runtime" {
  for_each = {
    for pair in setproduct(local.runtime_sas, keys(local.secret_env_all)) : "${pair[0]}|${pair[1]}" => pair
    if pair[0] != "job" || contains(keys(local.secret_env_job), pair[1])
  }
  project   = var.project_id
  secret_id = local.secret_env_all[each.value[1]]
  role      = "roles/secretmanager.secretAccessor"
  member    = module.service_accounts.members[each.value[0]]
}

# Services that add Cloud Tasks tasks must be allowed to act as the tasks identity.
resource "google_service_account_iam_member" "enqueue_as_tasks" {
  for_each           = toset(local.runtime_sas)
  service_account_id = module.service_accounts.ids["tasks"]
  role               = "roles/iam.serviceAccountUser"
  member             = module.service_accounts.members[each.value]
}

# The scheduler starts the sync and rules jobs.
resource "google_cloud_run_v2_job_iam_member" "scheduler_runs_jobs" {
  for_each = { sync = module.sync_job.name, rules = module.rules_job.name }
  project  = var.project_id
  location = var.region
  name     = each.value
  role     = "roles/run.invoker"
  member   = module.service_accounts.members["scheduler"]
}

# The API starts the sync job when an owner presses "Sync now" (it passes CONNECTION_ID as an override).
resource "google_cloud_run_v2_job_iam_member" "api_runs_sync" {
  project  = var.project_id
  location = var.region
  name     = module.sync_job.name
  role     = "roles/run.developer"
  member   = module.service_accounts.members["api"]
}

# ---------------- Data residency ----------------

# Logs of this cell stay in its region. The exclusion is on the project's _Default sink, and names only this cell's
# own services, jobs and database: logs of everything else in the project do not change.
locals {
  cell_log_filter = <<-EOT
    (resource.type="cloud_run_revision" AND resource.labels.service_name=("${local.api_name}" OR "${local.worker_name}" OR "${local.web_name}" OR "${local.prefix}-monitor"))
    OR (resource.type="cloud_run_job" AND resource.labels.job_name=("${local.sync_job_name}" OR "${local.rules_job_name}" OR "${local.migrate_job_name}"))
    OR (resource.type="cloudsql_database" AND resource.labels.database_id="${var.project_id}:${local.prefix}-pg")
  EOT
}

resource "google_logging_project_bucket_config" "cell" {
  count          = var.regional_logs ? 1 : 0
  project        = var.project_id
  location       = var.region
  bucket_id      = "${local.prefix}-logs"
  retention_days = 30
}

resource "google_logging_project_sink" "cell" {
  count                  = var.regional_logs ? 1 : 0
  project                = var.project_id
  name                   = "${local.prefix}-regional-logs"
  destination            = "logging.googleapis.com/${google_logging_project_bucket_config.cell[0].id}"
  filter                 = local.cell_log_filter
  unique_writer_identity = true
}

resource "google_logging_project_exclusion" "cell" {
  count      = var.regional_logs ? 1 : 0
  project    = var.project_id
  name       = "${local.prefix}-keep-in-region"
  filter     = local.cell_log_filter
  depends_on = [google_logging_project_sink.cell] # never drop a log line before it has somewhere else to go
}

module "load_balancer" {
  source     = "../regional_lb"
  count      = local.use_lb ? 1 : 0
  project_id = var.project_id
  region     = var.region
  prefix     = local.prefix
  network_id = module.network.vpc_id
  service    = module.web.name
  domain     = var.web_domain
  depends_on = [google_project_service.apis]
}
