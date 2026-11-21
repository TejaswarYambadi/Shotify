import io
import json

import pytest
import pytest_asyncio
from sqlalchemy import text

from app.core.logging import configure_logging, remove_logging_handler
from app.modules.analytics import service


class StubLookup:
    """CountryLookup test double: fixed answers, remembers what it was asked."""

    def __init__(self, answers: dict[str, str | None] | None = None):
        self.answers = answers or {}
        self.seen: list[str] = []

    def country(self, ip: str) -> str | None:
        self.seen.append(ip)
        return self.answers.get(ip)


@pytest.fixture
def stub_lookup():
    lk = StubLookup()
    previous = service.get_country_lookup()
    service.set_country_lookup(lk)
    yield lk
    service.set_country_lookup(previous)


class JsonLogs:
    def __init__(self, buf: io.StringIO):
        self._buf = buf

    @property
    def text(self) -> str:
        return self._buf.getvalue()

    def records(self) -> list[dict]:
        return [json.loads(line) for line in self.text.splitlines() if line.strip()]


@pytest.fixture
def json_logs(committed_client):
    """Capture the app's JSON log output (create_app already configured logging)."""
    buf = io.StringIO()
    handler = configure_logging(stream=buf)
    yield JsonLogs(buf)
    remove_logging_handler(handler)


@pytest_asyncio.fixture
async def committed_link(engine, committed_client):
    """A committed user + link (committed_client truncates everything afterwards)."""
    async with engine.begin() as conn:
        owner = (
            await conn.execute(
                text(
                    "INSERT INTO users (name, email, password_hash) "
                    "VALUES ('Ada', 'owner@x.io', 'x') RETURNING id"
                )
            )
        ).scalar_one()
        await conn.execute(text("INSERT INTO short_codes (code) VALUES ('spring-sale')"))
        link_id = (
            await conn.execute(
                text(
                    "INSERT INTO links (owner_id, code, is_custom_alias, destination_url) "
                    "VALUES (:o, 'spring-sale', false, 'https://example.com/x') RETURNING id"
                ),
                {"o": owner},
            )
        ).scalar_one()
    return type("L", (), {"id": link_id, "code": "spring-sale"})


async def dump_all_tables_as_text(engine) -> str:
    """Every row of every public table, rendered as text (the anti-goal check)."""
    out: list[str] = []
    async with engine.connect() as conn:
        tables = (
            await conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
        ).scalars()
        for t in list(tables):
            rows = await conn.execute(text(f'SELECT t::text FROM "{t}" AS t'))
            out.extend(f"{t}: {r[0]}" for r in rows)
    return "\n".join(out)


async def fetch_clicks(engine) -> list[dict]:
    async with engine.connect() as conn:
        rows = await conn.execute(text("SELECT * FROM clicks ORDER BY id"))
        return [dict(r._mapping) for r in rows]
