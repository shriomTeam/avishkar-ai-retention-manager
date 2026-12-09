import logging

from fastapi import Depends, FastAPI

from app.core.config import get_settings
from app.core.security import check_origin

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # URLs carry patient ids


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="Avishkar Retention Manager", docs_url="/docs" if s.env == "local" else None, redoc_url=None)

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"ok": True, "mode": s.app_mode}

    if s.app_mode == "worker":
        from app.worker import router as worker_router

        app.include_router(worker_router)
        return app

    # API mode: every module contributes one router. Cookie-authenticated routes also get the CSRF origin check.
    from app.modules.actions.router import router as actions_router
    from app.modules.admin.router import router as admin_router
    from app.modules.audit.router import router as audit_router
    from app.modules.brand.router import router as brand_router
    from app.modules.connectors.router import router as connectors_router
    from app.modules.outreach.router import router as outreach_router
    from app.modules.reports.router import router as reports_router
    from app.modules.rules.router import router as rules_router
    from app.modules.sync.router import router as sync_router
    from app.modules.tenancy.router import router as tenancy_router
    from app.modules.translation.router import router as translation_router
    from app.modules.webhooks.router import router as webhooks_router

    guard = [Depends(check_origin)]
    for r in (admin_router, tenancy_router, audit_router, brand_router, connectors_router, outreach_router, sync_router, actions_router, rules_router, reports_router, translation_router):
        app.include_router(r, prefix="/api", dependencies=guard)
    app.include_router(webhooks_router)  # public, signature checked
    return app


app = create_app()
