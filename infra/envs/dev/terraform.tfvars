# Non-secret settings for dev. Secrets (Twilio, SendGrid) are never put here: they come from GitHub secrets.
project_id     = "avishkar-market-intelligence"
project_number = "287171356403"
region         = "us-east1"

# Fill in when you have them, then run the Terraform apply workflow (or terraform apply).
google_client_id = ""

# Google emails of the Avishkar team. They can open /admin on the web address to create clinics.
platform_admin_emails = ["vishnu.arredhula@avishkar.app", "shriom.tyagi@avishkar.app"]

# Switch to twilio / sendgrid after you add the secrets.
sms_provider        = "mock"
email_provider      = "mock"
sendgrid_from_email = "noreply@example.com"
