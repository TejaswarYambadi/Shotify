import io

import pytest

from app.core.logging import configure_logging, remove_logging_handler


@pytest.fixture
def log_buffer():
    """Capture the app's JSON log output as raw text."""
    buf = io.StringIO()
    handler = configure_logging(stream=buf)
    yield buf
    remove_logging_handler(handler)


@pytest.fixture
def make_user(db_session):
    """Insert a user directly (bypassing registration). Returns the email used."""
    from sqlalchemy import text

    from app.modules.auth import passwords

    async def _make(
        email: str = "user@x.io",
        password: str = "correct-pass-1",
        *,
        name: str = "Ada",
        status: str = "active",
    ) -> str:
        await db_session.execute(
            text(
                "INSERT INTO users (name, email, password_hash, status, "
                "deletion_requested_at) VALUES (:n, :e, :h, :s, "
                "CASE WHEN :s = 'pending_deletion' THEN now() END)"
            ),
            {
                "n": name,
                "e": email,
                "h": await passwords.hash_password(password),
                "s": status,
            },
        )
        return email

    return _make
