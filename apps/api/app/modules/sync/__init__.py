"""Sync module: pulls PMS data into the patients tables. Public interface: sync_connection()."""

from app.modules.sync.service import sync_connection

__all__ = ["sync_connection"]
