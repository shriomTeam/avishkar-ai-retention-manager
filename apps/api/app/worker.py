"""Worker endpoints. Called by Cloud Tasks and Cloud Scheduler (private Cloud Run service, IAM protected).

A non-2xx answer makes Cloud Tasks retry, so every handler is safe to run twice.
"""

import logging
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.modules import actions, outreach, templates, whatsapp_connect, whatsapp_send
from app.orchestration import run_rules_job, run_sync_job

log = logging.getLogger(__name__)


def internal_auth(x_internal_token: str | None = Header(default=None)) -> None:
    token = get_settings().internal_token
    if token and x_internal_token != token:
        raise HTTPException(403, "Forbidden")


router = APIRouter(prefix="/internal", dependencies=[Depends(internal_auth)], tags=["worker"])


class ActionTask(BaseModel):
    action_id: uuid.UUID


@router.post("/ai/analyze")
def ai_analyze(task: ActionTask):
    """Prepare a card's message from the approved templates. No AI: the path keeps its old name for tasks in the queue."""
    with SessionLocal() as db:
        try:
            result = templates.write_action(db, task.action_id)
        except LookupError:
            raise HTTPException(404, "action not found") from None  # may not be committed yet: retry
        db.commit()
    return {"result": result}


@router.post("/outreach/send")
def outreach_send(task: ActionTask):
    with SessionLocal() as db:
        try:
            result = outreach.send_action(db, task.action_id)
        except LookupError:
            raise HTTPException(404, "action not found") from None
        db.commit()
    return {"result": result}


class MessageTask(BaseModel):
    message_id: uuid.UUID
    again: bool = False  # staff resolved a card: answer a text the agent saw before


@router.post("/inbound/process")
def inbound_process(task: MessageTask):
    """The reply agent: answers a patient's text, or hands it to staff. An auto-reply goes out right after."""
    with SessionLocal() as db:
        try:
            result = outreach.process_inbound(db, task.message_id, task.again)
        except LookupError:
            raise HTTPException(404, "message not found") from None  # may not be committed yet: retry
        db.commit()
        actions.dispatch_outbox(db)
        db.commit()
    return {"result": result}


@router.post("/outbox/dispatch")
def outbox_dispatch():
    """Safety net, called every minute by Cloud Scheduler."""
    with SessionLocal() as db:
        n = actions.dispatch_outbox(db)
        db.commit()
    return {"dispatched": n, "whatsapp_checked": whatsapp_answers(), "whatsapp_changed": whatsapp_connections(),
            "whatsapp_synced": whatsapp_syncs()}


def whatsapp_answers() -> int:
    """Has Meta approved, or stopped, a WhatsApp message? A problem here never stops the sending above."""
    try:
        with SessionLocal() as db:
            ids = templates.refresh_whatsapp(db)
            db.commit()
        actions.request_analysis(ids, again=True)
        return len(ids)
    except Exception:
        log.exception("could not read WhatsApp approvals")
        return 0


def whatsapp_connections() -> int:
    """Does Meta still accept each clinic's connection, and send its messages here? A problem never stops the rest."""
    try:
        with SessionLocal() as db:
            return whatsapp_send.check_connections(db)
    except Exception:
        log.exception("could not check WhatsApp connections")
        return 0


class SyncTask(BaseModel):
    CONNECTION_ID: uuid.UUID | None = None


def whatsapp_syncs() -> int:
    """The syncs Meta wants for a number that stays in the WhatsApp Business app. A problem never stops the rest."""
    try:
        with SessionLocal() as db:
            return whatsapp_connect.run_syncs(db)
    except Exception:
        log.exception("could not run WhatsApp syncs")
        return 0


@router.post("/sync")
def sync(task: SyncTask):
    """Local stand-in for the Cloud Run Job (cloud runs `python -m app.jobs sync`)."""
    if get_settings().queue_backend != "local":
        raise HTTPException(404)
    return run_sync_job(task.CONNECTION_ID)


@router.post("/rules")
def rules_run():
    if get_settings().queue_backend != "local":
        raise HTTPException(404)
    return {"created": run_rules_job()}
