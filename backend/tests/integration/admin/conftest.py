"""Fixtures for the admin CLI tests.

The CLI opens its own engine inside asyncio.run(), so these tests need data that is
really COMMITTED (not the rolled-back db_session) and the CLI is invoked from a worker
thread (a running event loop cannot host a nested asyncio.run). committed_client
truncates every table afterwards.
"""

import asyncio

import pytest
from sqlalchemy import text
from typer.testing import CliRunner

from app.cli import app as cli_app
from app.modules.auth import passwords

PW = "correct-pass-1"


@pytest.fixture
def cli(committed_client):
    """Run `linkforge <args>`; returns click's Result (stdout/stderr separated)."""
    runner = CliRunner()

    async def _run(*args: str):
        return await asyncio.to_thread(runner.invoke, cli_app, list(args))

    return _run


@pytest.fixture
def make_user(committed_client, engine):
    """Insert a committed user; returns the email."""

    async def _make(
        email: str,
        *,
        operator: bool = False,
        status: str = "active",
        password: str = PW,
    ) -> str:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO users (name, email, password_hash, status, is_operator, "
                    "deletion_requested_at) VALUES ('Ada', :e, :h, :s, :o, "
                    "CASE WHEN :s = 'pending_deletion' THEN now() END)"
                ),
                {
                    "e": email,
                    "h": await passwords.hash_password(password),
                    "s": status,
                    "o": operator,
                },
            )
        return email

    return _make


@pytest.fixture
def sql(engine):
    """Run a read query on a fresh connection; returns all rows."""

    async def _q(stmt: str, **params):
        async with engine.connect() as conn:
            return (await conn.execute(text(stmt), params)).all()

    return _q


@pytest.fixture
def audit_rows(sql):
    async def _rows():
        return await sql(
            "SELECT operator_id, action, target_type, target_id, reason "
            "FROM admin_audit_log ORDER BY id"
        )

    return _rows


@pytest.fixture
def user_id(sql):
    async def _id(email: str):
        return (await sql("SELECT id FROM users WHERE email = :e", e=email))[0][0]

    return _id


@pytest.fixture
async def operator(make_user):
    """An active operator; returns the email."""
    return await make_user("op@x.io", operator=True)


async def login(client, email: str) -> None:
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200


@pytest.fixture
def owned_link(committed_client, make_user):
    """Owner logs in and creates a link through the API; returns (code, link_id)."""

    async def _create(email: str = "owner@x.io", url: str = "https://example.com/a"):
        await make_user(email)
        await login(committed_client, email)
        r = await committed_client.post("/api/v1/links", json={"destination_url": url})
        assert r.status_code == 201, r.text
        body = r.json()
        return body["code"], body["id"]

    return _create
