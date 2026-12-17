"""Campaigns module: bulk email to dormant patients. Reuses the outbox, consent checks and email sending."""

from app.modules.campaigns.models import Campaign
from app.modules.campaigns.service import (
    CampaignError,
    Selection,
    Template,
    classify,
    create,
    preview,
    status,
)

__all__ = ["Campaign", "CampaignError", "Selection", "Template", "classify", "create", "preview", "status"]
