# Built from the repository root (docker build -f apps/monitor/Dockerfile .) so the dashboard uses the app's own
# stylesheets: one design, no copy in git.
FROM node:22-alpine AS assets
WORKDIR /assets
RUN npm install --no-save --ignore-scripts @tabler/icons-webfont@3.26.0 @fontsource-variable/inter@5.1.0

FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv
COPY apps/monitor/pyproject.toml ./
RUN python - <<'PY'
import tomllib, subprocess, sys
deps = tomllib.load(open("pyproject.toml", "rb"))["project"]["dependencies"]
subprocess.check_call([sys.executable, "-m", "pip", "install", *deps])
PY
COPY apps/monitor/monitor ./monitor
COPY apps/web/app/design.css apps/web/app/extras.css apps/web/app/polish.css apps/web/app/app-polish.css ./monitor/static/app-css/
COPY --from=assets /assets/node_modules/@tabler/icons-webfont/dist/tabler-icons.min.css ./monitor/static/vendor/tabler/
COPY --from=assets /assets/node_modules/@tabler/icons-webfont/dist/fonts ./monitor/static/vendor/tabler/fonts
COPY --from=assets /assets/node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2 ./monitor/static/vendor/inter.woff2
RUN useradd --uid 10001 --no-create-home app && chown -R app /srv
USER app
ENV PORT=8080
CMD ["sh", "-c", "exec uvicorn monitor.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips '*'"]

FROM base AS test
USER root
# The tests build the app's real tables, so a renamed column in apps/api breaks them here.
COPY apps/api/pyproject.toml /tmp/api-pyproject.toml
RUN python - <<'PY'
import tomllib, subprocess, sys
deps = tomllib.load(open("/tmp/api-pyproject.toml", "rb"))["project"]["dependencies"]
subprocess.check_call([sys.executable, "-m", "pip", "install", *deps, "pytest==8.3.4", "ruff==0.8.4"])
PY
COPY apps/api/app ./app
COPY apps/monitor/tests ./tests
USER app
CMD ["sh", "-c", "ruff check monitor tests && pytest -q"]
