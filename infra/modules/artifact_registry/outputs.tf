output "repository_id" {
  value = google_artifact_registry_repository.docker.repository_id
}

output "image_base" {
  description = "Prefix for image names, for example us-east1-docker.pkg.dev/PROJECT/retention-dev-docker."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.docker.repository_id}"
}
