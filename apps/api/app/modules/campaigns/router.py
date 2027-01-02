import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.message_rules import MedicineNamed
from app.core.security import Principal, require
from app.modules import actions
from app.modules.campaigns import service
from app.modules.campaigns.service import CampaignError, Selection, Template
from app.modules.tenancy import get_tenant

router = APIRouter(prefix="/bulk-email", tags=["bulk-email"])


class PreviewBody(BaseModel):
    template: Template
    selection: Selection
    sample_patient_id: uuid.UUID | None = None
    channels: list[str] = Field(default_factory=lambda: ["email"])  # any of "email", "sms", "whatsapp"


class SendBody(BaseModel):
    request_id: uuid.UUID  # made once when the confirm screen opens, so a double click is the same request
    template: Template
    selection: Selection
    expected_recipients: int | None = Field(default=None, ge=0)
    channels: list[str] = Field(default_factory=lambda: ["email"])
    confirm_medicine: bool = False


def _fail(exc: CampaignError):
    raise HTTPException(exc.status, str(exc)) from None


@router.get("/dormant")
def dormant(search: str | None = Query(default=None, max_length=100), offset: int = Query(0, ge=0),
            limit: int = Query(100, ge=1, le=200), channels: str = Query(default="email", max_length=30),
            whatsapp_template_id: uuid.UUID | None = None,
            p: Principal = Depends(require(perm.MESSAGES_BULK_SEND)), db: Session = Depends(get_db)):
    try:
        return service.dormant_page(db, get_tenant(db, p.tenant_id), search, offset, limit, channels.split(","),
                                    whatsapp_template_id)
    except CampaignError as exc:
        _fail(exc)


@router.post("/preview")
def preview(body: PreviewBody, p: Principal = Depends(require(perm.MESSAGES_BULK_SEND)), db: Session = Depends(get_db)):
    try:
        return service.preview(db, get_tenant(db, p.tenant_id), body.template, body.selection, body.sample_patient_id,
                               body.channels)
    except CampaignError as exc:
        _fail(exc)


@router.post("/test")
def test(body: PreviewBody, p: Principal = Depends(require(perm.MESSAGES_BULK_SEND)), db: Session = Depends(get_db)):
    """Send the rendered email to the signed-in user only."""
    try:
        return service.send_test(db, get_tenant(db, p.tenant_id), p.email, body.template, body.selection, body.sample_patient_id)
    except CampaignError as exc:
        _fail(exc)
    except Exception:
        raise HTTPException(502, "The email provider rejected the test email. Check the from address and the SendGrid key.") from None


@router.post("/send", status_code=202)
def send(body: SendBody, p: Principal = Depends(require(perm.MESSAGES_BULK_SEND)), db: Session = Depends(get_db)):
    try:
        campaign, created = service.create(db, get_tenant(db, p.tenant_id), p.email, body.request_id, body.template,
                                           body.selection, body.expected_recipients, body.channels,
                                           body.confirm_medicine)
    except CampaignError as exc:
        _fail(exc)
    except MedicineNamed as exc:
        raise HTTPException(428, str(exc)) from None
    db.commit()  # cards and outbox rows are saved together; then the first batch is handed to the queue
    if created:
        actions.dispatch_outbox(db)
        db.commit()
    return {**service.status(db, get_tenant(db, p.tenant_id), campaign.id), "duplicate": not created}


@router.get("/campaigns/{campaign_id}")
def campaign(campaign_id: uuid.UUID, p: Principal = Depends(require(perm.MESSAGES_BULK_SEND)), db: Session = Depends(get_db)):
    try:
        return service.status(db, get_tenant(db, p.tenant_id), campaign_id)
    except LookupError:
        raise HTTPException(404, "Campaign not found") from None
