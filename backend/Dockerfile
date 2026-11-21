# Dev stage: project + dev extras; backend/ is bind-mounted over /app/backend.
FROM python:3.12.8-slim AS dev
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /app/backend
COPY pyproject.toml ./
COPY app ./app
# Editable install so the bind-mounted live code is what gets imported.
RUN pip install -e ".[dev]"
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--reload"]

# Builder: non-editable install into an isolated venv (no dev extras, no build tools in the final image).
FROM python:3.12.8-slim AS builder
ENV PIP_NO_CACHE_DIR=1
WORKDIR /build
COPY pyproject.toml ./
COPY app ./app
RUN python -m venv /opt/venv && /opt/venv/bin/pip install .

# Prod stage: venv + migrations + scripts, non-root. The GeoIP .mmdb is mounted
# at /app/backend/data (never baked in); no client IP is ever logged (--no-access-log).
FROM python:3.12.8-slim AS prod
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" UVICORN_WORKERS=2
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
COPY --from=builder /opt/venv /opt/venv
WORKDIR /app/backend
COPY alembic.ini ./
COPY alembic ./alembic
COPY scripts ./scripts
USER app
EXPOSE 8000
# stdlib probe, no curl in the image
HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2).status == 200 else 1)"]
# Shell form of exec: expands UVICORN_WORKERS. --no-proxy-headers explicitly (uvicorn
# defaults it ON): the app reads X-Real-IP itself (core.security.client_ip), and
# nothing else may rewrite the client address from X-Forwarded-* headers.
CMD ["sh", "-c", "exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --workers ${UVICORN_WORKERS} --no-access-log --no-proxy-headers"]
