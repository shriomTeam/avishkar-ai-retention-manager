"""Imports every module's models so Alembic sees one metadata. Used by migrations only."""

from app.modules.actions.models import Action, Outbox  # noqa: F401
from app.modules.audit.models import AuditEvent  # noqa: F401
from app.modules.connectors.models import Connection  # noqa: F401
from app.modules.outreach.models import Message  # noqa: F401
from app.modules.patients.models import Appointment, Patient, PatientPackage, RiskSnapshot  # noqa: F401
from app.modules.reports.models import Outcome  # noqa: F401
from app.modules.tenancy.models import Tenant, User  # noqa: F401
