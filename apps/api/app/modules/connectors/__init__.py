"""Connectors module: platform registry, the three ingestion pipe contracts, and each platform's pipes.

Pipes: ApiPoller (pull), WebhookReceiver (push), CsvIngestor (file). All of them emit CanonicalEvent objects;
the `sync` module normalizes those into the canonical tables.
"""

from app.modules.connectors.base import (
    ApiPoller,
    AppointmentDTO,
    CanonicalEvent,
    CenterDTO,
    CsvIngestor,
    GuestDTO,
    InventoryDTO,
    PackageDTO,
    PmsConnector,
    SaleDTO,
    SaleLineDTO,
    ServiceDTO,
    StaffDTO,
    WebhookAuthError,
    WebhookReceiver,
)
from app.modules.connectors.csv_ingest import read_csv
from app.modules.connectors.http import ConnectorError
from app.modules.connectors.models import Connection
from app.modules.connectors.registry import PROVIDERS, ProviderSpec, get_provider
from app.modules.connectors.service import (
    active_connections,
    begin_sync,
    build_connector,
    build_csv_ingestor,
    build_poller,
    build_webhook_receiver,
    find_by_webhook_token,
    is_syncing,
    mark_synced,
    mark_webhook_received,
    sync_state,
)

__all__ = [
    "PROVIDERS", "ApiPoller", "AppointmentDTO", "CanonicalEvent", "CenterDTO", "Connection", "ConnectorError",
    "CsvIngestor", "GuestDTO", "InventoryDTO", "PackageDTO", "PmsConnector", "ProviderSpec", "SaleDTO", "SaleLineDTO",
    "ServiceDTO", "StaffDTO", "WebhookAuthError", "WebhookReceiver", "active_connections", "begin_sync",
    "build_connector", "build_csv_ingestor", "build_poller", "build_webhook_receiver", "find_by_webhook_token",
    "get_provider", "is_syncing", "mark_synced", "mark_webhook_received", "read_csv", "sync_state",
]
