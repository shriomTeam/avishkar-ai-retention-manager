"""Imports every module's models so Alembic sees one metadata. Used by migrations only."""

from app.core.sessions import LoginSession  # noqa: F401
from app.modules.actions.models import Action, MessageFeedback, Outbox  # noqa: F401
from app.modules.audit.models import AuditEvent  # noqa: F401
from app.modules.brand.models import BrandProfile  # noqa: F401
from app.modules.campaigns.models import Campaign  # noqa: F401
from app.modules.clinic_services.models import ClinicService  # noqa: F401
from app.modules.connectors.models import Connection  # noqa: F401
from app.modules.imports.models import ImportLog  # noqa: F401
from app.modules.nurture.models import NurtureImport, NurtureJourney  # noqa: F401
from app.modules.outreach.models import Message  # noqa: F401
from app.modules.patients.models import (  # noqa: F401  # noqa: F401
    Appointment,
    CatalogService,
    ConsentEvent,
    ErasedIdentity,
    InventoryItem,
    OptOut,
    Patient,
    PatientPackage,
    RiskSnapshot,
    Sale,
    StaffMember,
    Suppression,
)
from app.modules.reports.models import Outcome  # noqa: F401
from app.modules.sync.models import IngestEvent  # noqa: F401
from app.modules.templates.models import MessageTemplate, TemplateCriteria, TemplateJob  # noqa: F401
from app.modules.tenancy.models import Role, Tenant, User  # noqa: F401
from app.modules.translation.models import Translation  # noqa: F401
from app.modules.whatsapp.models import WhatsAppRate  # noqa: F401
from app.modules.whatsapp_connect.models import WhatsAppAccount, WhatsAppWebhookSeen  # noqa: F401
from app.modules.whatsapp_send.models import WhatsAppApp, WhatsAppProvider  # noqa: F401
