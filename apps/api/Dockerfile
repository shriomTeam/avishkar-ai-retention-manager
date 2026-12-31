# One image, three run modes: APP_MODE=api | worker | job
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv
COPY pyproject.toml ./
RUN python - <<'PY'
import tomllib, subprocess, sys
deps = tomllib.load(open("pyproject.toml", "rb"))["project"]["dependencies"]
subprocess.check_call([sys.executable, "-m", "pip", "install", *deps])
PY
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
RUN useradd --uid 10001 --no-create-home app && chown -R app /srv
USER app
# Set by the Release workflow. Part of the image, so a copy or a rollback still says what it is.
ARG APP_VERSION=dev
ARG APP_COMMIT=local
ENV PORT=8080 APP_VERSION=$APP_VERSION APP_COMMIT=$APP_COMMIT
CMD ["python", "-m", "app.entrypoint"]

FROM base AS test
USER root
RUN pip install pytest==8.3.4 ruff==0.8.4
COPY tests ./tests
USER app
CMD ["pytest", "-q"]
