output "queue_names" {
  value = { for k, q in google_cloud_tasks_queue.this : k => q.name }
}
