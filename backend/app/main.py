from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core import health
from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import (
    AccessLogMiddleware,
    OriginCheckMiddleware,
    RequestIdMiddleware,
)
from app.modules.analytics import public as analytics
from app.modules.analytics import router as analytics_router
from app.modules.auth import router as auth_router
from app.modules.links import router as links_router
from app.modules.redirect import router as redirect_router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging()
    dev = settings.ENV == "dev"

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # Once per worker process: open the GeoIP .mmdb (or fall back with one warning).
        analytics.startup(settings.GEOIP_DB_PATH)
        try:
            yield
        finally:
            analytics.shutdown()

    app = FastAPI(
        title="LinkForge",
        lifespan=lifespan,
        docs_url="/api/docs" if dev else None,  # docs in dev only (spec 8)
        openapi_url="/api/openapi.json" if dev else None,
        redoc_url=None,
    )
    register_error_handlers(app)
    # add_middleware: last added is outermost -> request id, access log, origin check.
    app.add_middleware(OriginCheckMiddleware, allowed_origin=settings.ALLOWED_ORIGIN)
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(health.router)
    app.include_router(auth_router.router)
    app.include_router(auth_router.me_router)
    app.include_router(links_router.router)
    app.include_router(analytics_router.router)
    app.include_router(redirect_router.router)  # LAST: /{code} must not shadow /api, /health
    return app
