"""POST /api/translate: the web app asks for the texts on screen in French."""

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import Principal, current_principal
from app.modules.translation import service

router = APIRouter(tags=["translation"])


class TranslateBody(BaseModel):
    lang: Literal["fr", "en"] = "fr"
    texts: list[str] = Field(max_length=service.MAX_TEXTS)

    @field_validator("texts")
    @classmethod
    def _length(cls, v: list[str]) -> list[str]:
        return [t[:service.MAX_CHARS] for t in v]


@router.post("/translate")
def translate(body: TranslateBody, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    return {"translations": service.translate_for_display(db, p.tenant_id, body.texts, body.lang)}
