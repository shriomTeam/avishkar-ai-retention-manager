locals {
  # Secrets Terraform generates itself.
  generated = {
    "session-secret" = random_password.session.result
    "secrets-key"    = replace(replace(random_id.fernet.b64_std, "+", "-"), "/", "_") # Fernet key: urlsafe base64, 32 bytes
    "database-url"   = var.database_url
  }
  # Secrets whose values come from other systems (GitHub secrets). An empty value becomes the word "unset",
  # because Secret Manager does not accept an empty secret.
  external = toset(nonsensitive(keys(var.external_values)))
}

resource "random_password" "session" {
  length  = 48
  special = false
}

resource "random_id" "fernet" {
  byte_length = 32
}

resource "google_secret_manager_secret" "generated" {
  for_each  = nonsensitive(toset(keys(local.generated)))
  project   = var.project_id
  secret_id = "${var.prefix}-${each.key}"
  labels    = var.labels
  replication {
    dynamic "auto" {
      for_each = var.location == "" ? [1] : []
      content {}
    }
    dynamic "user_managed" {
      for_each = var.location == "" ? [] : [var.location]
      content {
        replicas {
          location = user_managed.value
        }
      }
    }
  }
}

resource "google_secret_manager_secret_version" "generated" {
  for_each    = google_secret_manager_secret.generated
  secret      = each.value.id
  secret_data = local.generated[each.key]
}

resource "google_secret_manager_secret" "external" {
  for_each  = local.external
  project   = var.project_id
  secret_id = "${var.prefix}-${each.key}"
  labels    = var.labels
  replication {
    dynamic "auto" {
      for_each = var.location == "" ? [1] : []
      content {}
    }
    dynamic "user_managed" {
      for_each = var.location == "" ? [] : [var.location]
      content {
        replicas {
          location = user_managed.value
        }
      }
    }
  }
}

resource "google_secret_manager_secret_version" "external" {
  for_each    = google_secret_manager_secret.external
  secret      = each.value.id
  secret_data = var.external_values[each.key] == "" ? "unset" : var.external_values[each.key]
}
