"""Start a Cloud Run Job (cloud) or call the local worker (local). Used for long jobs such as sync."""

import logging

import google.auth
import httpx
from google.auth.transport.requests import AuthorizedSession

from app.core.config import get_settings
from app.core.events import emit
from app.core.tasks import enqueue

log = logging.getLogger(__name__)


def run_job(job_name: str, local_path: str, env: dict[str, str]) -> None:
    s = get_settings()
    if s.queue_backend == "local":
        enqueue(s.queue_ai, local_path, env)
        return
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    url = f"https://run.googleapis.com/v2/projects/{s.gcp_project}/locations/{s.run_region or s.cloud_tasks_location}/jobs/{job_name}:run"
    body = {"overrides": {"containerOverrides": [{"env": [{"name": k, "value": v} for k, v in env.items()]}]}}
    r = AuthorizedSession(creds).post(url, json=body, timeout=30)
    if r.status_code >= 300:
        log.error("run job %s failed: %s %s", job_name, r.status_code, r.text[:300])
        emit("job_start_failed", job=job_name.rsplit("-", 1)[-1], error=r.status_code)
        raise httpx.HTTPError(f"could not start job {job_name}")
