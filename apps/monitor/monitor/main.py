"""Routes. /events and /check are for Google's services. /api/* and the pages are for the team."""

import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from monitor import auth, checks, dashboard, ingest, mfa, notify, rules
from monitor.config import get_settings
from monitor.db import Recipient, SessionLocal, init_db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # the Slack address is a secret
log = logging.getLogger(__name__)

STATIC = Path(__file__).parent / "static"
MAX_PUSH_BYTES = 512 * 1024
MAX_RECIPIENTS = 20
EMAIL = r"^[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\"]+$"
Range = Literal["24h", "7d", "30d"]


def _local_timer(seconds: int) -> None:
    while True:
        try:
            checks.run_check()
        except Exception:
            log.exception("local check failed")
        time.sleep(seconds)


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    s.check_safe()
    try:
        init_db()
    except OperationalError:  # start anyway: the check must be able to say the database is down
        log.error("database not reachable at start")
    if s.is_local and s.local_check_seconds > 0:
        threading.Thread(target=_local_timer, args=(s.local_check_seconds,), daemon=True).start()
    yield


app = FastAPI(title="Retention monitor", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' https://accounts.google.com/gsi/client; "
        "style-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/style; "
        "frame-src https://accounts.google.com/gsi/; connect-src 'self' https://accounts.google.com/gsi/; "
        "img-src 'self' data:; frame-ancestors 'none'")
    response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api") else "no-cache"
    return response


def get_db():
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@app.get("/health")
def health():
    """For the Google uptime check. It does not touch the database: that has its own alert."""
    return {"ok": True}


# ---------- machine callers ----------

def _handle_event(event: dict) -> str:
    """Save, then check the rules this event belongs to, so a serious problem is told in seconds."""
    with SessionLocal() as db:
        if not ingest.save(db, event):
            return "duplicate"
        keys = rules.rules_for_event(event["name"])
        if keys:
            rules.evaluate(db, datetime.now(timezone.utc), only=keys)
        db.commit()
    if keys:
        with SessionLocal() as db:
            notify.send_pending(db, datetime.now(timezone.utc))
            db.commit()
    return "saved"


@app.post("/events")
def events(body: dict, request: Request):
    auth.require_machine(request, get_settings().push_service_account)
    if int(request.headers.get("content-length") or 0) > MAX_PUSH_BYTES:
        return {"result": "too_large"}  # 200: Pub/Sub must not send it for days
    try:
        entry, message_id = ingest.decode_push(body)
    except ValueError:
        return {"result": "unreadable"}
    event = ingest.to_event(entry, message_id)
    if event is None:
        return {"result": "ignored"}
    try:
        return {"result": _handle_event(event)}
    except OperationalError:
        checks.database_failed()
        raise HTTPException(503, "Database is not reachable") from None  # Pub/Sub tries again


@app.post("/check")
def check(request: Request):
    auth.require_machine(request, get_settings().scheduler_service_account)
    return checks.run_check()


# ---------- people ----------

class GoogleLogin(BaseModel):
    credential: str = Field(max_length=4096)


class MfaCode(BaseModel):
    ticket: str = Field(max_length=8000)
    code: str = Field(min_length=6, max_length=10)


class DevLogin(BaseModel):
    email: str = Field(max_length=320)


class RuleChange(BaseModel):
    threshold: int = Field(ge=0, le=100_000)
    window_minutes: int | None = Field(default=None, ge=1, le=1440)
    enabled: bool
    slack: bool
    email: bool


class RecipientBody(BaseModel):
    email: str = Field(max_length=254, pattern=EMAIL)


user = Depends(auth.current_user)
own_origin = Depends(auth.check_origin)


@app.get("/api/auth/config")
def auth_config():
    s = get_settings()
    mode = "dev" if s.auth_mode == "dev" and s.is_local else "google"
    return {"mode": mode, "google_client_id": s.google_client_id}


@app.post("/api/auth/google", dependencies=[own_origin])
def login_google(body: GoogleLogin, response: Response):
    email = auth.check_access(auth.google_email(body.credential))
    if get_settings().mfa_required:
        return {"mfa": mfa.begin(body.credential, email, "monitor")}
    auth.sign_in(response, email)
    return {"ok": True}


@app.post("/api/auth/mfa", dependencies=[own_origin])
def login_mfa(body: MfaCode, response: Response):
    auth.sign_in(response, mfa.finish(body.ticket, body.code, "monitor"))  # checks the allow list again
    return {"ok": True}


@app.post("/api/auth/dev-login", dependencies=[own_origin])
def login_dev(body: DevLogin, response: Response):
    s = get_settings()
    if s.auth_mode != "dev" or not s.is_local:
        raise HTTPException(404)
    auth.sign_in(response, body.email)
    return {"ok": True}


@app.post("/api/auth/logout", dependencies=[own_origin])
def logout(response: Response):
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


@app.get("/api/me")
def me(email: str = user):
    return {"email": email, "env": get_settings().cell or get_settings().env}


@app.get("/api/overview")
def overview(range: Range = "24h", clinic: uuid.UUID | None = None, email: str = user, db: Session = Depends(get_db)):
    return dashboard.overview(db, range, str(clinic) if clinic else None)


@app.get("/api/alerts")
def alerts(email: str = user, db: Session = Depends(get_db)):
    return dashboard.alerts_page(db)


@app.put("/api/rules/{key}", dependencies=[own_origin])
def change_rule(key: str, body: RuleChange, email: str = user, db: Session = Depends(get_db)):
    if key not in rules.RULES:
        raise HTTPException(404, "No such rule")
    cfg = rules.settings_for(db)[key]
    has_window = rules.RULES[key].window is not None
    if has_window and body.window_minutes is None:
        raise HTTPException(422, "This rule needs a time window")
    # "Minutes late", "failed checks" and "hours" of zero would alert on everything.
    if body.threshold == 0 and rules.RULES[key].threshold > 0 and not has_window:
        raise HTTPException(422, "The threshold must be 1 or more")
    cfg.threshold, cfg.enabled, cfg.slack, cfg.email = body.threshold, body.enabled, body.slack, body.email
    cfg.window_minutes = body.window_minutes if has_window else None
    cfg.updated_by, cfg.updated_at = email, datetime.now(timezone.utc)
    return {"ok": True}


@app.post("/api/test-alert", dependencies=[own_origin])
def test_alert(email: str = user, db: Session = Depends(get_db)):
    return dashboard.send_test_alert(db)


@app.post("/api/recipients", dependencies=[own_origin])
def add_recipient(body: RecipientBody, email: str = user, db: Session = Depends(get_db)):
    address = body.email.lower()
    if db.get(Recipient, address) is None and address not in get_settings().fixed_recipients:
        if len(notify.recipients(db)) >= MAX_RECIPIENTS:
            raise HTTPException(422, f"No more than {MAX_RECIPIENTS} addresses")
        db.add(Recipient(email=address, added_by=email, added_at=datetime.now(timezone.utc)))
    return {"ok": True}


@app.post("/api/recipients/remove", dependencies=[own_origin])  # POST: an address does not belong in a URL log
def remove_recipient(body: RecipientBody, email: str = user, db: Session = Depends(get_db)):
    row = db.get(Recipient, body.email.lower())
    if row is None:
        raise HTTPException(404, "That address is not on the list")
    db.delete(row)
    return {"ok": True}


@app.get("/api/logs")
def logs(range: Range = "24h", clinic: uuid.UUID | None = None, service: str | None = None, name: str | None = None,
         severity: str | None = None, before: datetime | None = None, email: str = user, db: Session = Depends(get_db)):
    return dashboard.logs(db, range, str(clinic) if clinic else None, service, name, severity, before)


app.mount("/static", StaticFiles(directory=STATIC, check_dir=False), name="static")


@app.get("/")
def page():
    return FileResponse(STATIC / "index.html")
