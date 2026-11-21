import httpx
import pytest

from app.core.config import Settings
from app.core.db import get_session
from app.main import create_app


async def test_health_live_returns_200(client):
    r = await client.get("/health/live")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_health_ready_returns_200_when_db_reachable(client):
    r = await client.get("/health/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok"}


async def test_health_ready_returns_503_when_db_unreachable(client, broken_db):
    r = await client.get("/health/ready")
    assert r.status_code == 503
    assert r.json()["database"] == "unreachable"


@pytest.mark.parametrize("env,status", [("dev", 200), ("prod", 404)])
async def test_openapi_docs_only_exposed_in_dev(env, status):
    app = create_app(
        Settings(
            ENV=env,
            SECRET_KEY="x" * 40,
            DATABASE_URL="postgresql+asyncpg://app:pw@db.internal:5432/linkforge",
            COOKIE_SECURE=True,  # prod refuses anything else
            _env_file=None,
        )
    )
    app.dependency_overrides[get_session] = lambda: None  # docs never touch the DB
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        assert (await c.get("/api/docs")).status_code == status
