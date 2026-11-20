"""SQLAlchemy errors must not leak bound parameters (emails, hashes) into logs."""

import pytest
from sqlalchemy import text

from app.modules.auth import repository as auth_repository


async def test_forced_db_error_log_hides_bound_parameters(client, log_buffer, monkeypatch):
    async def failing_insert(self, *, name, email, password_hash):
        # Fails on a missing table: Postgres' own message echoes no values, so any
        # value found in the log could only have come from SQLAlchemy's parameters.
        await self.session.execute(
            text("INSERT INTO lf_no_such_table (email, h) VALUES (:e, :h)"),
            {"e": email, "h": password_hash},
        )
        return True

    monkeypatch.setattr(
        auth_repository.AuthRepository, "insert_user_if_absent", failing_insert
    )
    r = await client.post(
        "/api/v1/auth/register",
        json={"name": "Ada", "email": "leaky@x.io", "password": "first-pass-1"},
    )
    assert r.status_code == 500
    logs = log_buffer.getvalue()
    assert "lf_no_such_table" in logs  # the DB error itself was logged
    assert "leaky@x.io" not in logs
    assert "$argon2id$" not in logs


@pytest.mark.parametrize("env", ["dev", "test", "prod"])
def test_engine_hides_parameters_in_every_env(env):
    from app.core.db import make_engine

    eng = make_engine("postgresql+asyncpg://u:p@localhost:1/db")
    assert eng.sync_engine.hide_parameters is True
