output "web_url" {
  value = module.web.uri
}

output "api_url" {
  value = module.api.uri
}

output "worker_url" {
  value = module.worker.uri
}

output "image_base" {
  description = "Prefix for image names."
  value       = module.artifact_registry.image_base
}

output "cloud_sql_connection_name" {
  value = module.cloud_sql.connection_name
}

output "twilio_inbound_webhook" {
  description = "Set this as the incoming message webhook on your Twilio number."
  value       = "${local.api_public_url}/webhooks/twilio/sms"
}

output "twilio_status_callback" {
  value = "${local.api_public_url}/webhooks/twilio/status"
}

output "sendgrid_event_webhook" {
  value = "${local.api_public_url}/webhooks/sendgrid/events"
}

output "monitor_url" {
  description = "Observability dashboard. Add it to the OAuth client's Authorized JavaScript origins."
  value       = module.monitoring.url
}
