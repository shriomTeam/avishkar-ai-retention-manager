import logging

from fastapi import Depends, FastAPI, Request

from app.core.config import get_settings
from app.core.events import emit
from app.core.security import check_origin

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # URLs carry patient ids


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="Avishkar Retention Manager", docs_url="/docs" if s.env == "local" else None, redoc_url=None)

    @app.get("/healthz", include_in_schema=False)
    @app.get("/health", include_in_schema=False)  # Cloud Run reserves /healthz on run.app: the monitor uses this one
    def healthz():
        return {"ok": True, "mode": s.app_mode}

    @app.middleware("http")
    async def report_errors(request: Request, call_next):
        try:
            return await call_next(request)
        except Exception as exc:
            if not getattr(exc, "_reported", False):
                emit("unhandled_error", error=exc)
            raise

    if s.app_mode == "worker":
        from app.worker import router as worker_router

        app.include_router(worker_router)
        if s.queue_backend == "local":  # no Cloud Scheduler on a laptop: hand scheduled sends (bulk batches) to the queue
            import threading
            import time

            def _tick():
                from app.core.db import SessionLocal
                from app.modules import actions
                from app.worker import whatsapp_answers, whatsapp_connections, whatsapp_syncs

                while True:
                    time.sleep(30)
                    try:
                        with SessionLocal() as db:
                            actions.dispatch_outbox(db)
                            db.commit()
                    except Exception:
                        logging.getLogger(__name__).exception("local outbox tick failed")
                    whatsapp_answers()
                    whatsapp_connections()
                    whatsapp_syncs()

            app.add_event_handler("startup", lambda: threading.Thread(target=_tick, daemon=True).start())
        return app

    # API mode: every module contributes one router. Cookie-authenticated routes also get the CSRF origin check.
    from app.modules.actions.router import router as actions_router
    from app.modules.admin.router import router as admin_router
    from app.modules.audit.router import router as audit_router
    from app.modules.brand.router import router as brand_router
    from app.modules.campaigns.router import router as campaigns_router
    from app.modules.clinic_services.router import router as services_router
    from app.modules.connectors.router import router as connectors_router
    from app.modules.erasure.router import router as erasure_router
    from app.modules.imports.router import router as imports_router
    from app.modules.nurture.router import router as nurture_router
    from app.modules.outreach.router import public_router as unsubscribe_router
    from app.modules.outreach.router import router as outreach_router
    from app.modules.reports.router import router as reports_router
    from app.modules.rules.router import router as rules_router
    from app.modules.sync.router import router as sync_router
    from app.modules.templates.router import router as templates_router
    from app.modules.tenancy.router import router as tenancy_router
    from app.modules.timeline.router import router as timeline_router
    from app.modules.translation.router import router as translation_router
    from app.modules.webhooks.router import router as webhooks_router
    from app.modules.whatsapp.router import router as whatsapp_cost_router
    from app.modules.whatsapp_connect import check_config as check_whatsapp_config
    from app.modules.whatsapp_connect.router import router as whatsapp_router
    from app.modules.whatsapp_connect.router import webhook_router as whatsapp_webhook_router
    from app.modules.whatsapp_send.router import router as whatsapp_admin_router

    check_whatsapp_config()  # mock mode never starts outside a laptop

    guard = [Depends(check_origin)]
    for r in (admin_router, tenancy_router, audit_router, brand_router, campaigns_router, connectors_router, outreach_router, sync_router, actions_router, rules_router, reports_router, translation_router, nurture_router, templates_router, timeline_router, erasure_router, services_router, imports_router, whatsapp_cost_router, whatsapp_router, whatsapp_admin_router):
        app.include_router(r, prefix="/api", dependencies=guard)
    app.include_router(unsubscribe_router, prefix="/api")  # public: the patient has no session; the token is the proof
    app.include_router(webhooks_router)  # public, signature checked
    app.include_router(whatsapp_webhook_router)  # public: Meta signs every call
    return app


app = create_app()
