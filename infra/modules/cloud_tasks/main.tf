resource "google_cloud_tasks_queue" "this" {
  for_each = var.queues
  project  = var.project_id
  location = var.region
  name     = "${var.prefix}-${each.key}"

  rate_limits {
    max_dispatches_per_second = each.value.max_dispatches_per_second
    max_concurrent_dispatches = each.value.max_concurrent_dispatches
  }

  retry_config {
    max_attempts  = each.value.max_attempts
    min_backoff   = "10s"
    max_backoff   = "300s"
    max_doublings = 4
  }
}

# Only the listed identities may add tasks, and only to these queues.
resource "google_cloud_tasks_queue_iam_member" "enqueuer" {
  for_each = {
    for pair in setproduct(keys(var.queues), keys(var.enqueuer_members)) : "${pair[0]}|${pair[1]}" => pair
  }
  project  = var.project_id
  location = var.region
  name     = google_cloud_tasks_queue.this[each.value[0]].name
  role     = "roles/cloudtasks.enqueuer"
  member   = var.enqueuer_members[each.value[1]]
}
