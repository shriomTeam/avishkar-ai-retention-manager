from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Run mode: the same image starts as api, worker or job.
    app_mode: Literal["api", "worker", "job"] = "api"
    env: str = "local"
    # What this server runs. Built into the image by the Release workflow.
    app_version: str = "dev"
    app_commit: str = "local"
    # Which region's data this server holds. One server never holds both: each region is its own full deployment.
    region: Literal["us", "eu"] = "us"
    # Address of the other region's web app, shown as a link on the sign-in page. Empty hides the link.
    other_region_url: str = ""

    database_url: str = "postgresql+psycopg://retention:retention@localhost:5432/retention"

    # Auth
    auth_mode: Literal["dev", "google"] = "dev"
    google_client_id: str = ""
    # Two-step sign-in (authenticator app) through Google Identity Platform. Applies when auth_mode is "google".
    mfa_required: bool = False
    identity_api_key: str = ""
    session_secret: str = "dev-session-secret-change-me"
    session_hours: int = 12  # longest life of a sign-in
    session_idle_minutes: int = 15  # signed out after this long with no input from the person
    # Platform admins (you, not clinics). Comma-separated Google emails allowed to open /admin.
    platform_admin_emails: str = ""
    admin_session_hours: int = 8
    cookie_secure: bool = False
    # Fernet key (urlsafe base64, 32 bytes). Encrypts PMS API keys in the database.
    secrets_key: str = "ZGV2LW9ubHkta2V5LWRldi1vbmx5LWtleS0xMjM0NTY="
    allowed_origin: str = "http://localhost:3000"

    # GCP and Gemini
    gcp_project: str = ""
    gemini_model: str = "gemini-3.1-flash-lite"
    # "us" keeps AI processing of patient text inside the United States. "global" gives no say over where it runs.
    gemini_location: str = "us"
    ai_enabled: bool = True
    # Never on by default. True would let the AI read what patients write (reply drafts, auto-reply) and the messages
    # on screen (display translation). Outreach never uses it: those messages come from approved templates.
    ai_patient_data_allowed: bool = False

    # Queues
    queue_backend: Literal["local", "cloudtasks"] = "local"
    cloud_tasks_location: str = "us-east1"
    # Region of the Cloud Run jobs. Empty means the same as Cloud Tasks (they differ in the EU: no Tasks in Paris).
    run_region: str = ""
    queue_ai: str = "retention-dev-ai"
    queue_outreach: str = "retention-dev-outreach"
    job_sync_name: str = "retention-dev-sync"
    job_rules_name: str = "retention-dev-rules"
    worker_url: str = "http://worker:8080"
    tasks_service_account: str = ""
    internal_token: str = ""

    # Monitor service. Only used on a laptop: in the cloud, event lines travel through Cloud Logging.
    events_url: str = ""
    events_token: str = ""

    # Outreach providers
    sms_provider: Literal["mock", "twilio"] = "mock"
    email_provider: Literal["mock", "sendgrid"] = "mock"
    # WhatsApp for clinics that a platform admin has not set up in /admin/whatsapp. "twilio" uses the same Twilio account,
    # from a WhatsApp sender registered there. Meta's own API is set up per clinic in the admin panel, with its keys.
    whatsapp_provider: Literal["mock", "twilio"] = "mock"
    meta_graph_url: str = "https://graph.facebook.com"
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    # Optional. A Messaging Service that holds the registered US A2P 10DLC campaign. New numbers join it.
    twilio_messaging_service_sid: str = ""
    # Clinics may use only numbers whose Twilio friendly name starts with this text (or numbers they buy in the app).
    # Use "*" to offer every number in the Twilio account.
    twilio_pool_prefix: str = "retention"
    sendgrid_api_key: str = ""
    sendgrid_from_email: str = "noreply@example.com"
    sendgrid_webhook_public_key: str = ""
    public_base_url: str = "http://localhost:8000"
    web_base_url: str = "http://localhost:3000"  # where patients open the unsubscribe page; also proxies /api
    # Bulk email: how many go out per batch, the gap between batches, and the most recipients in one campaign.
    bulk_email_batch_size: int = 50
    bulk_email_batch_seconds: int = 60
    bulk_email_max_recipients: int = 2000

    # Connect WhatsApp (Meta Embedded Signup). Nothing here is needed to start the app: without the four Meta
    # values the Connect card says WhatsApp is not available yet. "mock" fakes Meta for a laptop and is refused
    # at start-up anywhere but ENV=local. Keep the app secret and the verify token in the secret manager.
    whatsapp_connect_mode: Literal["meta", "mock", "off"] = "meta"
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_es_config_id: str = ""
    meta_webhook_verify_token: str = ""
    # Lets a clinic keep its number in the WhatsApp Business app (coexistence). Off unless this site turns it on.
    whatsapp_coexistence: bool = False
    # For every call to Meta. A version lasts about two years: https://developers.facebook.com/docs/graph-api/changelog
    meta_graph_version: str = "v27.0"

    # PMS
    zenoti_base_url: str = "https://api.zenoti.com"
    zenoti_calls_per_minute: int = 55  # Zenoti allows 60 per minute per organization

    # Business defaults (tenants may override in tenants.settings)
    dormant_days: int = 60
    attribution_days: int = 30  # a booking made this long after our outreach is credited to it
    risk_critical: int = 80
    risk_high: int = 60
    risk_watch: int = 40
    today_digest_size: int = 8
    max_messages_per_patient_per_7d: int = 1
    action_cooldown_days: int = 30
    reactivation_rate: float = 0.15
    booking_url: str = ""
    review_url: str = ""
    email_from_name: str = ""
    email_from_address: str = ""
    email_reply_to: str = ""
    email_postal_address: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
