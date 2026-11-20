from fastapi import FastAPI

from app.core import health
from app.core.config import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    dev = settings.ENV == "dev"
    app = FastAPI(
        title="LinkForge",
        docs_url="/api/docs" if dev else None,  # docs in dev only (spec 8)
        openapi_url="/api/openapi.json" if dev else None,
        redoc_url=None,
    )
    app.include_router(health.router)
    return app
