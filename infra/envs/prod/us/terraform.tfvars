# Prod, US cell.
project_id     = "avishkar-market-intelligence"
project_number = "287171356403"
env            = "prod"
region         = "us-east1"

# Public value (not a secret). It is shown in the browser at sign-in. One OAuth client serves every cell: add each
# cell's web address to its authorized JavaScript origins.
google_client_id = "287171356403-u3jh8c76tmocjqc9eldi9viq15aepn23.apps.googleusercontent.com"

platform_admin_emails = ["vishnu.arredhula@avishkar.app", "shriom.tyagi@avishkar.app", "shriomtyagi1998@gmail.com", "skkaushik212@gmail.com", "sarthakkaushik1999@gmail.com", "ayushtripathi218@gmail.com"]

sms_provider        = "twilio"
email_provider      = "sendgrid"
sendgrid_from_email = "noreply@avishkar.app"
alert_emails        = ["vishnu.arredhula@avishkar.app"]
mfa_required        = true

# Small shared database, to save cost: no availability guarantee and few connections (about 25). Before real clinics
# depend on prod, set sql_tier = "db-custom-1-3840" (the database restarts; data stays) and then raise max_instances.
sql_tier      = "db-f1-micro"
max_instances = 2

# Terraform maps this domain to retention-prod-web. The CI account must be a verified owner of avishkar.app.
web_domain = "retention.avishkar.app"
