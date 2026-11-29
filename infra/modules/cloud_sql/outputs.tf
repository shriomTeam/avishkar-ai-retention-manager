output "connection_name" {
  value = google_sql_database_instance.this.connection_name
}

output "database_url" {
  description = "SQLAlchemy URL that uses the private IP of the instance. The connection is encrypted."
  sensitive   = true
  value       = "postgresql+psycopg://${google_sql_user.app.name}:${random_password.db.result}@${google_sql_database_instance.this.private_ip_address}:5432/${google_sql_database.app.name}?sslmode=require"
}
