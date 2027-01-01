from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "dev-monitor-secret-change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "local"
    cell: str = ""  # e.g. prod-eu: named in every alert, so two cells cannot be mistaken
    database_url: str = "postgresql+psycopg://retention:retention@localhost:5432/retention"

    # Dashboard sign-in
    auth_mode: Literal["dev", "google"] = "dev"
    google_client_id: str = ""
    mfa_required: bool = False  # authenticator-app code after Google
    identity_api_key: str = ""
    gcp_project: str = ""
    allowed_emails: str = ""
    session_secret: str = DEV_SECRET
    session_hours: int = 12
    cookie_secure: bool = False

    # Who may call /events and /check. In the cloud: a Google-signed token from these service accounts.
    push_audience: str = ""  # this service's own URL
    push_service_account: str = ""
    scheduler_service_account: str = ""
    events_token: str = ""  # local only

    # What is watched
    api_url: str = ""
    web_url: str = ""
    worker_url: str = ""
    queue_names: str = ""

    # Where alerts go
    slack_webhook_url: str = ""
    alert_emails: str = ""
    sendgrid_api_key: str = ""
    sendgrid_from_email: str = ""
    public_url: str = "http://localhost:8090"

    local_check_seconds: int = 0  # > 0: run the check on a timer (there is no Cloud Scheduler on a laptop)
    retention_days: int = 30

    @property
    def is_local(self) -> bool:
        return self.env == "local"

    @property
    def emails_allowed(self) -> set[str]:
        return {e.strip().lower() for e in self.allowed_emails.split(",") if e.strip()}

    @property
    def queues(self) -> list[str]:
        return [q.strip() for q in self.queue_names.split(",") if q.strip()]

    @property
    def slack_url(self) -> str:
        # Terraform stores "unset" for an empty secret.
        return self.slack_webhook_url if self.slack_webhook_url.startswith("http") else ""

    @property
    def fixed_recipients(self) -> list[str]:
        """From the deployment settings. The Alerts page shows them but cannot remove them."""
        return [e.strip().lower() for e in self.alert_emails.split(",") if e.strip()]

    @property
    def email_ready(self) -> bool:
        """SendGrid is set up. Email also needs at least one recipient."""
        return bool(self.sendgrid_api_key not in ("", "unset") and self.sendgrid_from_email)

    def check_safe(self) -> None:
        """Refuse to start outside a laptop with development settings."""
        if self.is_local:
            return
        problems = []
        if self.auth_mode != "google":
            problems.append("AUTH_MODE must be google")
        if self.mfa_required and (self.identity_api_key in ("", "unset") or not self.gcp_project):
            problems.append("MFA_REQUIRED needs IDENTITY_API_KEY and GCP_PROJECT")
        if self.session_secret == DEV_SECRET or len(self.session_secret) < 32:
            problems.append("SESSION_SECRET must be a long random value")
        if not self.push_audience or not self.push_service_account:
            problems.append("PUSH_AUDIENCE and PUSH_SERVICE_ACCOUNT are required")
        if problems:
            raise RuntimeError("unsafe monitor settings: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()
