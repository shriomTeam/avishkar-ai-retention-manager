output "dns_records" {
  value = {
    address     = "A ${var.domain} ${google_compute_address.this.address}"
    certificate = one([for r in google_certificate_manager_dns_authorization.this.dns_resource_record : "${r.type} ${r.name} ${r.data}"])
  }
}
