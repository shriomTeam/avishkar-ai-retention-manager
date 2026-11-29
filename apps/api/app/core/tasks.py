"""Queue abstraction. Cloud Tasks in the cloud, a plain HTTP call to the worker locally."""

import json
import logging
import threading
import time
from datetime import datetime, timezone

import httpx

from app.core.config import get_settings

log = logging.getLogger(__name__)


def enqueue(queue: str, path: str, payload: dict, task_id: str | None = None, run_at: datetime | None = None) -> None:
    """Enqueue an HTTP task for the worker service. task_id gives de-duplication in Cloud Tasks."""
    s = get_settings()
    if s.queue_backend == "cloudtasks":
        _enqueue_cloud_tasks(queue, path, payload, task_id, run_at)
    else:
        _enqueue_local(path, payload, run_at)


def _enqueue_cloud_tasks(queue, path, payload, task_id, run_at):
    from google.api_core.exceptions import AlreadyExists
    from google.cloud import tasks_v2
    from google.protobuf import timestamp_pb2

    s = get_settings()
    client = tasks_v2.CloudTasksClient()
    parent = client.queue_path(s.gcp_project, s.cloud_tasks_location, queue)
    task: dict = {
        "http_request": {
            "http_method": tasks_v2.HttpMethod.POST,
            "url": f"{s.worker_url}{path}",
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(payload).encode(),
            "oidc_token": {"service_account_email": s.tasks_service_account, "audience": s.worker_url},
        }
    }
    if task_id:
        task["name"] = client.task_path(s.gcp_project, s.cloud_tasks_location, queue, task_id)
    if run_at:
        ts = timestamp_pb2.Timestamp()
        ts.FromDatetime(run_at.astimezone(timezone.utc))
        task["schedule_time"] = ts
    try:
        client.create_task(request={"parent": parent, "task": task})
    except AlreadyExists:
        log.info("task %s already exists, skipping", task_id)


def _enqueue_local(path, payload, run_at):
    s = get_settings()
    delay = max((run_at - datetime.now(timezone.utc)).total_seconds(), 0) if run_at else 0

    def _run():
        time.sleep(delay + 0.5)  # let the caller's transaction commit first
        headers = {"x-internal-token": s.internal_token} if s.internal_token else {}
        for attempt in range(5):
            try:
                r = httpx.post(f"{s.worker_url}{path}", json=payload, headers=headers, timeout=120)
                if r.status_code < 300:
                    return
                log.warning("local task %s failed (%s): %s", path, r.status_code, r.text[:200])
            except httpx.HTTPError as exc:
                log.warning("local task %s error: %s", path, exc)
            time.sleep(2 * (attempt + 1))

    threading.Thread(target=_run, daemon=False).start()
