"""Connectors module: PMS connections and the connector contract. Only Zenoti exists in the MVP."""

from app.modules.connectors.base import AppointmentDTO, GuestDTO, PackageDTO, PmsConnector
from app.modules.connectors.models import Connection
from app.modules.connectors.service import (
    active_connections,
    begin_sync,
    build_connector,
    is_syncing,
    mark_synced,
    sync_state,
)

__all__ = ["AppointmentDTO", "Connection", "GuestDTO", "PackageDTO", "PmsConnector",
           "active_connections", "begin_sync", "build_connector", "is_syncing", "mark_synced", "sync_state"]
