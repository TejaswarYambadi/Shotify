from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings


class Base(DeclarativeBase):
    """Declarative base for all module models."""


def make_engine(url: str | None = None) -> AsyncEngine:
    """The one way to build an engine (app and tests alike).

    hide_parameters=True in every ENV: SQLAlchemy error text otherwise embeds bound
    values (emails, password hashes, session token hashes), and that text reaches
    the logs through the generic-500 traceback. Debugging loses little: the SQL
    itself is still shown, and values can be reproduced from the request.

    Pool size / overflow / checkout timeout come from Settings (DB_POOL_*).
    """
    settings = get_settings()
    return create_async_engine(
        url or settings.DATABASE_URL,
        pool_pre_ping=True,
        hide_parameters=True,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_timeout=settings.DB_POOL_TIMEOUT_SECONDS,
    )


engine = make_engine()
SessionMaker = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request."""
    async with SessionMaker() as session:
        yield session
