"""One image, three run modes. APP_MODE=api|worker serves HTTP. APP_MODE=job runs `python -m app.jobs $JOB`."""

import os
import sys

mode = os.environ.get("APP_MODE", "api")
if mode == "job":
    os.execvp(sys.executable, [sys.executable, "-m", "app.jobs", os.environ.get("JOB", "")])
os.execvp(sys.executable, [
    sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0",
    "--port", os.environ.get("PORT", "8080"), "--proxy-headers", "--forwarded-allow-ips", "*",
])
