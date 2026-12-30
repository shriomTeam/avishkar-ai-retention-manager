"""Cloud Run Job entry: `python -m app.jobs sync|rules|scrub-log-names|attribution|bootstrap|demo|sample-reports`
(the last two are local only).

scrub-log-names removes patient names from old-style activity log entries. Every deploy runs it.

attribution recalculates the credited bookings. It only reports the change unless ATTRIBUTION_APPLY=1.
TENANT_ID limits it to one clinic."""

import logging
import os
import sys
import uuid

from app.orchestration import run_attribution_job, run_rules_job, run_scrub_log_names_job, run_sync_job

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # URLs carry patient ids


def bootstrap_tenant() -> int:
    """Create the first clinic and its owner. Reads BOOTSTRAP_* environment variables. Safe to run twice."""
    from app.core.db import SessionLocal
    from app.modules.tenancy import (
        check_region_timezone,
        create_tenant_with_owner,
        default_timezone,
        validate_timezone,
    )
    from app.modules.tenancy.service import get_user_by_email

    email = os.environ.get("BOOTSTRAP_OWNER_EMAIL", "").strip().lower()
    name = os.environ.get("BOOTSTRAP_TENANT_NAME", "").strip()
    if not email or not name:
        logging.error("set BOOTSTRAP_OWNER_EMAIL and BOOTSTRAP_TENANT_NAME")
        return 2
    try:
        zone = check_region_timezone(validate_timezone(os.environ.get("BOOTSTRAP_TIMEZONE") or default_timezone()))
    except ValueError as exc:
        logging.error("%s", exc)
        return 2
    with SessionLocal() as db:
        if get_user_by_email(db, email):
            logging.info("owner already exists, nothing to do")
            return 0
        t = create_tenant_with_owner(db, name, os.environ.get("BOOTSTRAP_LOCATION", ""), email,
                                     os.environ.get("BOOTSTRAP_OWNER_NAME", ""))
        t.timezone = zone
        t.sms_from_number = os.environ.get("BOOTSTRAP_SMS_FROM_NUMBER") or None  # Twilio number, E.164
        db.commit()
        logging.info("created clinic %s with owner %s", name, email)
    return 0


def main() -> int:
    name = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("JOB", "")
    if name == "sync":
        cid = os.environ.get("CONNECTION_ID")
        result = run_sync_job(uuid.UUID(cid) if cid else None)
        logging.info("sync done: %s", result)
        return 1 if result["failed"] else 0
    if name == "rules":
        logging.info("rules done: %s new actions", run_rules_job())
        return 0
    if name == "scrub-log-names":
        logging.info("activity log: names removed from %s entries", run_scrub_log_names_job())
        return 0
    if name == "attribution":
        tid = os.environ.get("TENANT_ID")
        apply = os.environ.get("ATTRIBUTION_APPLY") == "1"
        for row in run_attribution_job(apply, uuid.UUID(tid) if tid else None):
            logging.info("attribution %s: before %s, after %s", row["tenant_id"], row["before"], row["after"])
        logging.info("saved" if apply else "preview only, nothing saved (set ATTRIBUTION_APPLY=1 to save)")
        return 0
    if name == "sample-reports":  # local only: a made-up clinic with known figures
        from app.sample_reports import run as run_sample

        return run_sample()
    if name == "bootstrap":
        return bootstrap_tenant()
    if name == "demo":  # local only: fake outreach history so every page has data
        from app.demo import run as run_demo

        return run_demo()
    logging.error("unknown job %r (use sync, rules, scrub-log-names, attribution, bootstrap, demo or sample-reports)", name)
    return 2


if __name__ == "__main__":
    sys.exit(main())
