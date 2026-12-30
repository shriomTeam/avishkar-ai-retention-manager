output "web_url" {
  value = module.stack.web_url
}

output "api_url" {
  value = module.stack.api_url
}

output "image_base" {
  value = module.stack.image_base
}

output "twilio_inbound_webhook" {
  value = module.stack.twilio_inbound_webhook
}

output "twilio_status_callback" {
  value = module.stack.twilio_status_callback
}

output "sendgrid_event_webhook" {
  value = module.stack.sendgrid_event_webhook
}

output "monitor_url" {
  value = module.stack.monitor_url
}

output "domain_dns_records" {
  value = module.stack.domain_dns_records
}
