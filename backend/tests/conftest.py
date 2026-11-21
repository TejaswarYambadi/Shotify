import os
import subprocess
import sys
from pathlib import Path

# Must run before the app reads settings: point the app and alembic at the test DB.
# Hermetic: compose env_file passes the developer .env into the container, so every
# Settings field is removed from the environment first (only TEST_DATABASE_URL is
# kept), then exactly the values the suite needs are set. app.core.config only
# defines the Settings class here; nothing reads the environment until get_settings().
from app.core.config import Settings  # noqa: E402
from tests.hermetic import scrub_settings_env  # noqa: E402

scrub_settings_env(os.environ, Settings.model_fields)
os.environ["LINKFORGE_ENV_FILE"] = ""  # no dotenv at all: a backend/.env cannot leak in
os.environ["PUBLIC_HOST"] = "localhost:8080"
os.environ["ALLOWED_ORIGIN"] = "http://localhost:8080"
os.environ["COOKIE_SECURE"] = "false"
os.environ["ENV"] = "test"
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://linkforge:linkforge@postgres:5432/linkforge_test",
)
os.environ["SECRET_KEY"] = "test-only-secret-key-0123456789-abcdefghij"

import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
)

from app.core.config import get_settings  # noqa: E402
from app.core import db  # noqa: E402
from app.core.db import get_session, make_engine  # noqa: E402
from app.main import create_app  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parent.parent
TEST_URL = os.environ["DATABASE_URL"]


@pytest.fixture(scope="session", autouse=True)
def _migrated_db():
    """Migrate the test database once per session."""
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        check=True,
        env=os.environ.copy(),
    )


@pytest_asyncio.fixture
async def engine():
    # Per-test engine: avoids pooled connections crossing event loops.
    eng = make_engine(TEST_URL)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def db_session(engine):
    """One connection per test; outer transaction rolled back at the end."""
    async with engine.connect() as conn:
        outer = await conn.begin()
        session = AsyncSession(
            bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
        )
        try:
            yield session
        finally:
            await session.close()
            await outer.rollback()


def _http_client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        headers={"Origin": get_settings().ALLOWED_ORIGIN},
    )


@pytest_asyncio.fixture
async def client(db_session, monkeypatch):
    app = create_app()
    # analytics.record_click opens its OWN session (R6 exception): bind it to this
    # test's connection (savepoints) so clicks join the rolled-back transaction.
    monkeypatch.setattr(
        db,
        "SessionMaker",
        async_sessionmaker(
            bind=db_session.bind,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ),
    )

    async def _override():
        yield db_session

    app.dependency_overrides[get_session] = _override
    async with _http_client(app) as c:
        c.app = app  # exposed so fixtures can alter overrides
        yield c


@pytest_asyncio.fixture
async def committed_client(engine, monkeypatch):
    """Real committed sessions; all tables truncated afterwards."""
    maker = async_sessionmaker(engine, expire_on_commit=False)
    # record_click's own sessions use the per-test engine (no cross-loop pool reuse).
    monkeypatch.setattr(db, "SessionMaker", maker)
    app = create_app()

    async def _override():
        async with maker() as s:
            yield s

    app.dependency_overrides[get_session] = _override
    try:
        async with _http_client(app) as c:
            c.app = app  # lets tests open extra clients (other users) on the same app
            yield c
    finally:
        async with engine.begin() as conn:
            rows = await conn.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname='public' "
                    "AND tablename <> 'alembic_version'"
                )
            )
            names = [f'"{r[0]}"' for r in rows]
            if names:
                await conn.execute(
                    text(f"TRUNCATE {', '.join(names)} RESTART IDENTITY CASCADE")
                )


@pytest_asyncio.fixture
async def broken_db(client):
    """Make the session's DB calls fail, simulating an unreachable database."""

    class _Dead:
        async def execute(self, *args, **kwargs):
            raise ConnectionRefusedError("db down")

    async def _dead():
        yield _Dead()

    client.app.dependency_overrides[get_session] = _dead
    yield
