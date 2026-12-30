# Non-secret settings for dev. Secrets (Twilio, SendGrid) are never put here: they come from GitHub secrets.
project_id     = "avishkar-market-intelligence"
project_number = "287171356403"
region         = "us-east1"
env            = "dev"

# Public value (not a secret). It is shown in the browser at sign-in.
google_client_id = "287171356403-u3jh8c76tmocjqc9eldi9viq15aepn23.apps.googleusercontent.com"

# Google emails of the Avishkar team. They can open /admin on the web address to create clinics.
platform_admin_emails = ["vishnu.arredhula@avishkar.app", "shriom.tyagi@avishkar.app", "shriomtyagi1998@gmail.com", "skkaushik212@gmail.com", "sarthakkaushik1999@gmail.com"]

# Real providers. The keys come from GitHub secrets.
sms_provider        = "twilio"
email_provider      = "sendgrid"
sendgrid_from_email = "noreply@avishkar.app"

# Always get monitor alerts by email, and the "monitor is down" email from Google. Add other people on the
# monitor's Alerts page.
alert_emails = ["vishnu.arredhula@avishkar.app"]

# retention.avishkar.app is mapped to this cell's web service today. Dev uses its run.app address: when the domain
# moves to prod, delete this line. Until then it lets sign-in on the domain keep working.
extra_allowed_origins = ["https://retention.avishkar.app"]

# Two-step sign-in. Needs the Google provider in Identity Platform and the IDENTITY_API_KEY secret (infra/README.md).
# If sign-in fails for everyone, set this back to false and merge.
mfa_required = true
