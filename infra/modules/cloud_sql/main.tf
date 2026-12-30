resource "random_password" "db" {
  length  = 32
  special = false
}

resource "google_sql_database_instance" "this" {
  project             = var.project_id
  name                = var.name
  region              = var.region
  database_version    = "POSTGRES_17"
  deletion_protection = var.deletion_protection

  # The VPC peering must exist before the instance can get a private IP.
  depends_on = [var.private_connection_id]

  settings {
    tier              = var.tier
    edition           = "ENTERPRISE"
    availability_type = "ZONAL"
    disk_type         = "PD_HDD"
    disk_size         = var.disk_size_gb
    disk_autoresize   = true
    user_labels       = var.labels

    # Google-side protection: the instance cannot be deleted from the console or gcloud either, not only by Terraform.
    deletion_protection_enabled = var.deletion_protection

    # Private IP only. Cloud Run reaches it through the VPC.
    ip_configuration {
      ipv4_enabled    = false
      private_network = var.network_id
      ssl_mode        = "ENCRYPTED_ONLY"
    }

    backup_configuration {
      enabled                        = var.backups_enabled
      point_in_time_recovery_enabled = var.backups_enabled # restore to any moment in the retention window
      location                       = var.backup_location != "" ? var.backup_location : null
    }

    database_flags {
      name  = "log_min_duration_statement"
      value = "1000"
    }

    # Slow-query log lines would otherwise include the query's values (names, phone numbers, message text).
    # 0 keeps the statement but drops the values. Errors already default to 0 (log_parameter_max_length_on_error).
    database_flags {
      name  = "log_parameter_max_length"
      value = "0"
    }
  }
}

resource "google_sql_database" "app" {
  project  = var.project_id
  instance = google_sql_database_instance.this.name
  name     = var.database_name
}

resource "google_sql_user" "app" {
  project  = var.project_id
  instance = google_sql_database_instance.this.name
  name     = var.user_name
  password = random_password.db.result
}