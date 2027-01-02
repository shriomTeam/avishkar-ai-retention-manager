# Prod, EU cell. No French patient data before a lawyer approves (infra/README.md).
project_id     = "avishkar-market-intelligence"
project_number = "287171356403"
env            = "prod"
name_suffix    = "-eu"

data_region         = "eu"
region              = "europe-west9" # Paris
tasks_region        = "europe-west1" # Belgium: Cloud Tasks is not in Paris. A task holds record ids only.
gemini_location     = "eu"
secret_location     = "europe-west9"
sql_backup_location = "europe-west9"
regional_logs       = true

# Public value (not a secret). It is shown in the browser at sign-in. One OAuth client serves every cell: add each
# cell's web address to its authorized JavaScript origins.
google_client_id = "287171356403-u3jh8c76tmocjqc9eldi9viq15aepn23.apps.googleusercontent.com"

platform_admin_emails = ["vishnu.arredhula@avishkar.app", "shriom.tyagi@avishkar.app", "shriomtyagi1998@gmail.com", "ayushtripathi218@gmail.com", "skkaushik212@gmail.com", "sarthakkaushik1999@gmail.com"]

sms_provider        = "twilio"
email_provider      = "sendgrid"
sendgrid_from_email = "noreply@avishkar.app"
alert_emails        = ["vishnu.arredhula@avishkar.app"]
mfa_required        = true

# Small shared database, to save cost: no availability guarantee and few connections (about 25). Before real clinics
# depend on prod, set sql_tier = "db-custom-1-3840" (the database restarts; data stays) and then raise max_instances.
sql_tier      = "db-f1-micro"
max_instances = 2

# The domain builds the load balancer. After the apply, add the DNS records from `terraform output domain_dns_records`.
# The run.app address keeps working for sign-in.
web_domain    = "eu.retention.avishkar.app"
load_balancer = true
