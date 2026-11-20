import pytest
from sqlalchemy import text

PW = "correct-pass-1"


async def register_and_login(client, email: str) -> None:
    """Register through the API and log in; the client keeps the session cookie."""
    r = await client.post(
        "/api/v1/auth/register", json={"name": "Ada", "email": email, "password": PW}
    )
    assert r.status_code == 202
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200


@pytest.fixture
async def user_client(client):
    """The standard client, logged in as owner@x.io."""
    await register_and_login(client, "owner@x.io")
    return client


@pytest.fixture
def insert_link(db_session):
    """Insert short_codes + links rows directly; returns the link id (str)."""

    async def _insert(
        owner_email,
        code,
        *,
        title=None,
        url="https://example.com/p",
        deleted=False,
        disabled=False,
        created_at=None,
    ) -> str:
        await db_session.execute(
            text("INSERT INTO short_codes (code) VALUES (:c)"), {"c": code}
        )
        row = await db_session.execute(
            text(
                "INSERT INTO links (owner_id, code, is_custom_alias, title, "
                "destination_url, deleted_at, disabled_at, created_at) "
                "SELECT id, :c, false, :t, :u, "
                "CASE WHEN :d THEN now() END, CASE WHEN :x THEN now() END, "
                "COALESCE(CAST(:ca AS timestamptz), now()) "
                "FROM users WHERE email = :e RETURNING id"
            ),
            {
                "c": code,
                "t": title,
                "u": url,
                "d": deleted,
                "x": disabled,
                "ca": created_at,
                "e": owner_email,
            },
        )
        link_id = str(row.scalar_one())
        # Release the session's savepoint so a service-level rollback() (error
        # paths) cannot discard seeded rows; the outer test txn still rolls back.
        await db_session.commit()
        return link_id

    return _insert
