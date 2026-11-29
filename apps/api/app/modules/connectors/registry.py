"""The platform registry: one entry per medspa platform, from the Platform Integration Roadmap.

Onboarding a new platform = add its pipe classes and fill in `poller` / `webhook` / `csv` here. Nothing else in
the app (sync, normalizer, webhooks router, Connections page) needs to change.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from app.modules.connectors.base import ApiPoller, CsvIngestor, WebhookReceiver
from app.modules.connectors.csv_ingest import GenericCsvIngestor
from app.modules.connectors.zenoti import ZenotiConnector, ZenotiCsvIngestor, ZenotiWebhookReceiver


@dataclass(frozen=True)
class CredentialField:
    name: str
    label: str
    secret: bool = True
    help: str = ""


@dataclass(frozen=True)
class ProviderSpec:
    key: str
    name: str
    logo: str
    tier: int  # 1 strong public API, 2 gated/partner API, 3 webhook/CSV only, 0 not a platform
    pipes: tuple[str, ...]  # what the platform offers: api, webhook, csv
    auth: str
    credentials: tuple[CredentialField, ...] = ()
    notes: str = ""
    # Factories. None = pipe not built yet. Built pipes make the platform "supported".
    poller: Callable[[dict, dict], ApiPoller] | None = None  # (credentials, settings-ish config) -> poller
    webhook: Callable[[str | None, dict], WebhookReceiver] | None = None  # (signing secret, config) -> receiver
    csv: Callable[[str], CsvIngestor] | None = None  # (clinic timezone) -> ingestor
    entities: tuple[str, ...] = field(default=("client", "appointment", "sale"))
    integrated_elsewhere: bool = False  # Avishkar already has this integration outside this app

    @property
    def built_pipes(self) -> tuple[str, ...]:
        return tuple(p for p, f in (("api", self.poller), ("webhook", self.webhook), ("csv", self.csv)) if f)

    @property
    def supported(self) -> bool:
        return bool(self.built_pipes)


def _zenoti_poller(creds: dict, cfg: dict) -> ApiPoller:
    return ZenotiConnector(creds["api_key"], cfg["base_url"], cfg["calls_per_minute"])


def _zenoti_webhook(secret: str | None, cfg: dict) -> WebhookReceiver:
    return ZenotiWebhookReceiver(secret, cfg.get("webhook_signature_header"))


_ZENOTI_KEY = CredentialField("api_key", "API key", help="Zenoti Admin > Setup > Apps > Backend app > API key")
_CENTER = CredentialField("center_id", "Center ID", secret=False)

PROVIDERS: dict[str, ProviderSpec] = {p.key: p for p in [
    # ---- Tier 1: strong public APIs ----
    ProviderSpec("boulevard", "Boulevard", "BV", 1, ("api", "webhook", "csv"), "GraphQL, API key + secret",
                 (CredentialField("api_key", "API key"), CredentialField("api_secret", "API secret"),
                  CredentialField("business_id", "Business ID", secret=False)),
                 "Reference ApiPoller per roadmap. Self-serve sandbox."),
    ProviderSpec("mindbody", "Mindbody", "MB", 1, ("api", "webhook", "csv"), "REST v6, API key + SiteId + staff token",
                 (CredentialField("api_key", "API key"), CredentialField("site_id", "Site ID", secret=False),
                  CredentialField("staff_username", "Staff username", secret=False),
                  CredentialField("staff_password", "Staff password"))),
    ProviderSpec("zenoti", "Zenoti", "ZN", 1, ("api", "webhook", "csv"), "REST, long-lived API key (~1 yr)",
                 (_ZENOTI_KEY, _CENTER),
                 "Webhooks need the Zenoti API package (ask the clinic's CSM).",
                 poller=_zenoti_poller, webhook=_zenoti_webhook, csv=ZenotiCsvIngestor,
                 entities=("client", "appointment", "sale")),
    ProviderSpec("pabau", "Pabau", "PB", 1, ("api", "webhook", "csv"), "REST API key + webhooks",
                 (CredentialField("api_key", "API key"),)),
    ProviderSpec("nextech", "Nextech", "NX", 1, ("api", "csv"), "FHIR (STU3/R4), OAuth 2.0",
                 (CredentialField("client_id", "Client ID", secret=False), CredentialField("client_secret", "Client secret")),
                 "Order access via the Nextech Community portal."),
    # ---- Tier 2: gated or partner-only APIs ----
    ProviderSpec("jane", "Jane App", "JN", 2, ("api", "csv"), "REST, OAuth 2.0 (PKCE), partner-only",
                 notes="No webhooks; polling only, 100 req/min per endpoint. Partner approval 2-4 weeks."),
    ProviderSpec("vagaro", "Vagaro", "VG", 2, ("api", "webhook", "csv"), "REST + webhooks, OAuth 2.0",
                 notes="Disabled by default; request form (5-7 days); needs Vagaro payments."),
    ProviderSpec("patientnow", "PatientNow", "PN", 2, ("api", "csv"), "Patient API, vendor-issued keys",
                 (CredentialField("api_key", "API key"),), "Paid add-on, no sandbox."),
    ProviderSpec("symplast", "Symplast", "SY", 2, ("api",), "Existing Avishkar integration",
                 notes="Already integrated outside this app; port it onto ApiPoller when convenient.",
                 integrated_elsewhere=True),
    # ---- Tier 3: webhook or CSV only ----
    ProviderSpec("mangomint", "Mangomint", "MM", 3, ("webhook", "csv"), "Outbound webhooks ($50/mo add-on)",
                 notes="Reference WebhookReceiver per roadmap. No history: pair with CSV backfill."),
    ProviderSpec("aesthetic_record", "Aesthetic Record", "AR", 3, ("csv",), "Leads endpoint, API token on request",
                 notes="CSV is the main path."),
    ProviderSpec("aestheticspro", "AestheticsPro", "AP", 3, ("webhook", "csv"), "Outbound webhooks (Executive+)",
                 notes="$25/location/month. Target not confirmed."),
    # ---- Any clinic: plain CSV ----
    ProviderSpec("csv", "CSV upload", "CSV", 0, ("csv",), "File upload", csv=GenericCsvIngestor),
]}


def get_provider(key: str) -> ProviderSpec:
    spec = PROVIDERS.get(key)
    if spec is None:
        raise ValueError(f"unknown platform {key}")
    return spec
