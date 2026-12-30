# A regional external load balancer in front of one Cloud Run service. TLS ends in the region, not at a global edge.
# HTTPS only: browsers already refuse plain HTTP for every .app domain.

resource "google_compute_subnetwork" "proxy" {
  project       = var.project_id
  name          = "${var.prefix}-lb-proxy"
  region        = var.region
  network       = var.network_id
  ip_cidr_range = var.proxy_cidr
  purpose       = "REGIONAL_MANAGED_PROXY"
  role          = "ACTIVE"
}

resource "google_compute_address" "this" {
  project      = var.project_id
  name         = "${var.prefix}-lb-ip"
  region       = var.region
  network_tier = "STANDARD"
}

resource "google_compute_region_network_endpoint_group" "this" {
  project               = var.project_id
  name                  = "${var.prefix}-lb-neg"
  region                = var.region
  network_endpoint_type = "SERVERLESS"
  cloud_run {
    service = var.service
  }
}

resource "google_compute_region_backend_service" "this" {
  project               = var.project_id
  name                  = "${var.prefix}-lb-backend"
  region                = var.region
  load_balancing_scheme = "EXTERNAL_MANAGED"
  protocol              = "HTTPS"
  backend {
    group           = google_compute_region_network_endpoint_group.this.id
    balancing_mode  = "UTILIZATION"
    capacity_scaler = 1.0
  }
}

resource "google_compute_region_url_map" "this" {
  project         = var.project_id
  name            = "${var.prefix}-lb"
  region          = var.region
  default_service = google_compute_region_backend_service.this.id
}

resource "google_certificate_manager_dns_authorization" "this" {
  project  = var.project_id
  name     = "${var.prefix}-web"
  location = var.region
  domain   = var.domain
}

resource "google_certificate_manager_certificate" "this" {
  project  = var.project_id
  name     = "${var.prefix}-web"
  location = var.region
  managed {
    domains            = [var.domain]
    dns_authorizations = [google_certificate_manager_dns_authorization.this.id]
  }
}

resource "google_compute_region_target_https_proxy" "this" {
  project                          = var.project_id
  name                             = "${var.prefix}-lb-https"
  region                           = var.region
  url_map                          = google_compute_region_url_map.this.id
  certificate_manager_certificates = [google_certificate_manager_certificate.this.id]
}

resource "google_compute_forwarding_rule" "this" {
  project               = var.project_id
  name                  = "${var.prefix}-lb-443"
  region                = var.region
  network               = var.network_id
  ip_address            = google_compute_address.this.id
  network_tier          = "STANDARD"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  port_range            = "443"
  target                = google_compute_region_target_https_proxy.this.id
  depends_on            = [google_compute_subnetwork.proxy]
}
