"""Settings › Brand voice. Everyone in the clinic can read it; owners change it and try it out."""

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import Principal, current_principal, require_owner
from app.modules import ai_agent, audit
from app.modules.brand import service
from app.modules.tenancy import get_tenant, tenant_setting

router = APIRouter(prefix="/brand-voice", tags=["brand"])

FIELD_NAMES = {"tones": "tone", "formality": "formality", "emoji": "emojis", "greeting": "greeting",
               "sign_off": "sign-off", "use_words": "words to use", "avoid_words": "words to avoid", "about": "about",
               "difference": "what makes you different", "services": "services", "answers": "approved answers",
               "examples": "example messages"}


def _out(db: Session, tenant_id) -> dict:
    s = get_settings()
    return {**service.voice_record(db, tenant_id), "tones": list(service.TONES), "max_tones": service.MAX_TONES,
            "ai_enabled": bool(s.ai_enabled and s.gcp_project)}


@router.get("")
def read_voice(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    return _out(db, p.tenant_id)


@router.put("")
def save_voice(body: service.BrandVoice, p: Principal = Depends(require_owner), db: Session = Depends(get_db)):
    version, changed = service.save_voice(db, p.tenant_id, body, p.email)
    if changed:
        names = ", ".join(FIELD_NAMES.get(k, k) for k in changed)
        audit.record(db, p.tenant_id, "brand_voice_changed", f"{p.email} updated the brand voice (version {version}): {names}",
                     actor_type="user", actor_id=p.email, meta={"fields": changed, "version": version})
    return _out(db, p.tenant_id)


class PreviewBody(BaseModel):
    voice: service.BrandVoice
    scenario: Literal["reactivation", "review_request", "reply"] = "reactivation"


@router.post("/preview")
def preview(body: PreviewBody, p: Principal = Depends(require_owner), db: Session = Depends(get_db)):
    """Sample messages for a made-up patient, in the voice on screen (saved or not). Nothing is stored or sent."""
    t = get_tenant(db, p.tenant_id)
    return ai_agent.preview_voice(body.voice, t.name, tenant_setting(t, "booking_url") or None,
                                  tenant_setting(t, "review_url") or None, body.scenario)
