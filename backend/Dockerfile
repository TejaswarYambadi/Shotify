# Dev stage: project + dev extras; backend/ is bind-mounted over /app/backend.
FROM python:3.12.8-slim AS dev
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /app/backend
COPY pyproject.toml ./
COPY app ./app
# Editable install so the bind-mounted live code is what gets imported.
RUN pip install -e ".[dev]"
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--reload"]
