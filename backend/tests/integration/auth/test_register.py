import asyncio

import pytest
from sqlalchemy import text

from app.core.security import ip_fingerprint
from app.modules.auth import passwords

URL = "/api/v1/auth/register"
MSG = {"message": "Registration received. Log in to continue."}


async def register(client, email, password, name="Ada", headers=None):
    return await client.post(
        URL, json={"name": name, "email": email, "password": password}, headers=headers
    )


async def login(client, email, password):
    return await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )


def _comparable_headers(r) -> dict[str, str]:
    # X-Request-ID differs per request by design; everything else must match.
    return {k: v for k, v in r.headers.items() if k.lower() != "x-request-id"}


async def _count(db_session, sql: str) -> int:
    return (await db_session.execute(text(sql))).scalar_one()


async def test_register_new_email_returns_202_and_creates_user(client, db_session):
    r = await register(client, "  New.User@Example.COM ", "first-pass-1", name="Ada")
    assert r.status_code == 202
    assert r.json() == MSG

    rows = (
        await db_session.execute(
            text("SELECT name, email, password_hash, status, is_operator FROM users")
        )
    ).all()
    assert len(rows) == 1
    name, email, pw_hash, status, is_operator = rows[0]
    assert (name, email, status, is_operator) == (
        "Ada",
        "new.user@example.com",
        "active",
        False,
    )
    assert pw_hash.startswith("$argon2id$") and "first-pass-1" not in pw_hash
    assert await passwords.verify_password("first-pass-1", pw_hash)


async def test_register_records_attempt_with_ip_hmac_only(client, db_session):
    await register(client, "a@x.io", "first-pass-1")
    rows = (
        await db_session.execute(
            text("SELECT kind, email_lower, ip_hmac FROM auth_attempts")
        )
    ).all()
    assert len(rows) == 1
    kind, email_lower, ip_hmac = rows[0]
    assert (kind, email_lower) == ("register", "a@x.io")
    assert bytes(ip_hmac) == ip_fingerprint("127.0.0.1")


async def test_register_existing_email_returns_identical_response_and_keeps_old_password(
    client, db_session
):
    r1 = await register(client, "a@x.io", "first-pass-1")
    r2 = await register(client, "A@X.io ", "second-pass-2", name="Mallory")
    assert (
        (r1.status_code, r1.json(), dict(r1.cookies))
        == (r2.status_code, r2.json(), dict(r2.cookies))
        == (202, MSG, {})
    )
    assert _comparable_headers(r1) == _comparable_headers(r2)
    assert "set-cookie" not in r1.headers and "set-cookie" not in r2.headers

    # Existing account untouched: one row, original name and password.
    rows = (await db_session.execute(text("SELECT name, password_hash FROM users"))).all()
    assert len(rows) == 1
    assert rows[0][0] == "Ada"
    assert await passwords.verify_password("first-pass-1", rows[0][1])
    assert not await passwords.verify_password("second-pass-2", rows[0][1])


async def test_register_existing_email_old_password_still_logs_in(client):
    await register(client, "a@x.io", "first-pass-1")
    await register(client, "A@X.io ", "second-pass-2")
    assert (await login(client, "a@x.io", "first-pass-1")).status_code == 200


@pytest.mark.parametrize("status", ["suspended", "pending_deletion"])
async def test_register_email_of_inactive_account_returns_identical_response(
    client, db_session, status
):
    r1 = await register(client, "s@x.io", "first-pass-1")
    await db_session.execute(
        text(
            "UPDATE users SET status = :s, deletion_requested_at = "
            "CASE WHEN :s = 'pending_deletion' THEN now() END"
        ),
        {"s": status},
    )
    r2 = await register(client, "s@x.io", "second-pass-2")
    assert (r2.status_code, r2.json()) == (r1.status_code, r1.json()) == (202, MSG)
    assert _comparable_headers(r1) == _comparable_headers(r2)
    assert await _count(db_session, "SELECT count(*) FROM users") == 1


async def test_register_never_sets_cookie(client):
    r = await register(client, "c@x.io", "first-pass-1")
    assert "lf_session" not in r.cookies
    assert "set-cookie" not in r.headers


@pytest.mark.parametrize("pw", ["short7c", "x" * 129])
async def test_register_rejects_password_length(client, db_session, pw):
    r = await register(client, "p@x.io", pw)
    assert r.status_code == 422
    assert r.json()["code"] == "validation_failed"
    assert pw not in r.text  # raw password never echoed back
    assert await _count(db_session, "SELECT count(*) FROM users") == 0


@pytest.mark.parametrize("pw", ["exactly8", "y" * 128])
async def test_register_accepts_password_length_bounds(client, pw):
    assert (await register(client, "b@x.io", pw)).status_code == 202


@pytest.mark.parametrize(
    "body",
    [
        {"name": "Ada", "email": "not-an-email", "password": "first-pass-1"},
        {"name": "Ada", "email": "a@b", "password": "first-pass-1"},
        {"name": "Ada", "email": "a b@x.io", "password": "first-pass-1"},
        {"name": "Ada", "email": ("a" * 250) + "@x.io", "password": "first-pass-1"},
        {"name": "", "email": "a@x.io", "password": "first-pass-1"},
        {"name": "   ", "email": "a@x.io", "password": "first-pass-1"},
        {"name": "n" * 101, "email": "a@x.io", "password": "first-pass-1"},
        {"email": "a@x.io", "password": "first-pass-1"},
    ],
)
async def test_register_rejects_bad_email_and_empty_name(client, db_session, body):
    r = await client.post(URL, json=body)
    assert r.status_code == 422
    assert r.headers["content-type"].startswith("application/problem+json")
    assert await _count(db_session, "SELECT count(*) FROM users") == 0


@pytest.mark.parametrize(
    "body",
    [
        {"name": "Ada\u0000", "email": "a@x.io", "password": "first-pass-1"},
        {"name": "Ada", "email": "a\u0000@x.io", "password": "first-pass-1"},
        {"name": "Ada\u001b[31m", "email": "a@x.io", "password": "first-pass-1"},
        {"name": "Ada", "email": "a@x.io\u007f", "password": "first-pass-1"},
        {"name": "A\u0085da", "email": "a@x.io", "password": "first-pass-1"},
    ],
)
async def test_register_rejects_control_characters_with_422(client, db_session, body):
    r = await client.post(URL, json=body)
    assert r.status_code == 422
    assert r.json()["code"] == "validation_failed"
    assert await _count(db_session, "SELECT count(*) FROM users") == 0


async def test_register_attempt_is_counted_even_when_request_fails_after_hashing(
    client, db_session, monkeypatch
):
    """A failure after the rate-limit step must not roll back the attempt row."""

    async def boom(raw: str) -> str:
        raise RuntimeError("simulated failure after the limit check")

    monkeypatch.setattr(passwords, "hash_password", boom)
    for i in range(10):
        r = await register(client, f"f{i}@x.io", "first-pass-1")
        assert r.status_code == 500
    monkeypatch.undo()
    r = await register(client, "after@x.io", "first-pass-1")
    assert r.status_code == 429
    assert await _count(db_session, "SELECT count(*) FROM auth_attempts") == 11


async def test_register_rate_limited_request_does_not_hash(client, monkeypatch):
    for i in range(10):
        await register(client, f"q{i}@x.io", "first-pass-1")
    calls: list[str] = []

    async def spy(raw: str) -> str:
        calls.append(raw)
        return "unused"

    monkeypatch.setattr(passwords, "hash_password", spy)
    assert (await register(client, "q99@x.io", "first-pass-1")).status_code == 429
    assert calls == []


@pytest.mark.committed
async def test_register_concurrent_burst_from_one_ip_lets_at_most_10_through(
    committed_client, engine
):
    results = await asyncio.gather(
        *(register(committed_client, f"burst{i}@x.io", "first-pass-1") for i in range(15))
    )
    codes = [r.status_code for r in results]
    assert set(codes) <= {202, 429}
    assert codes.count(202) <= 10
    assert codes.count(429) >= 5
    async with engine.connect() as conn:
        users = (await conn.execute(text("SELECT count(*) FROM users"))).scalar_one()
    assert users == codes.count(202)


async def test_register_with_foreign_origin_is_rejected(client):
    r = await register(
        client, "o@x.io", "first-pass-1", headers={"Origin": "https://evil.test"}
    )
    assert r.status_code == 403


async def test_register_rate_limit_11th_attempt_per_ip_returns_429_with_retry_after(
    client, db_session
):
    for i in range(10):
        r = await register(client, f"u{i}@x.io", "first-pass-1")
        assert r.status_code == 202, i
    # The 11th attempt is blocked whether its email is new or already registered.
    for email in ("u0@x.io", "brand-new@x.io"):
        r = await register(client, email, "first-pass-1")
        assert r.status_code == 429
        assert r.json()["code"] == "rate_limited"
        assert 1 <= int(r.headers["Retry-After"]) <= 3600
    assert await _count(db_session, "SELECT count(*) FROM users") == 10


async def test_register_rate_limit_is_per_ip(client):
    for i in range(10):
        assert (await register(client, f"v{i}@x.io", "first-pass-1")).status_code == 202
    other = await register(
        client, "w@x.io", "first-pass-1", headers={"X-Real-IP": "198.51.100.7"}
    )
    assert other.status_code == 202


async def test_register_rate_limit_ignores_attempts_older_than_an_hour(
    client, db_session
):
    for i in range(10):
        await register(client, f"t{i}@x.io", "first-pass-1")
    await db_session.execute(
        text("UPDATE auth_attempts SET attempted_at = now() - interval '61 minutes'")
    )
    assert (await register(client, "fresh@x.io", "first-pass-1")).status_code == 202


async def test_register_hashes_password_in_both_paths(client, monkeypatch):
    calls: list[str] = []
    real = passwords.hash_password

    async def spy(raw: str) -> str:
        calls.append(raw)
        return await real(raw)

    monkeypatch.setattr(passwords, "hash_password", spy)
    await register(client, "h@x.io", "first-pass-1")  # new email
    await register(client, "H@x.io", "second-pass-2")  # existing email
    assert calls == ["first-pass-1", "second-pass-2"]


async def test_register_never_logs_password_or_ip(client, log_buffer):
    await register(
        client, "l@x.io", "very-secret-pw-9", headers={"X-Real-IP": "203.0.113.77"}
    )
    logs = log_buffer.getvalue()
    assert logs  # the access log did run
    assert "very-secret-pw-9" not in logs
    assert "203.0.113.77" not in logs


@pytest.mark.committed
async def test_concurrent_registration_same_new_email_both_202_one_row(
    committed_client, engine
):
    r1, r2 = await asyncio.gather(
        register(committed_client, "race@x.io", "first-pass-1"),
        register(committed_client, "RACE@x.io", "second-pass-2"),
    )
    assert (r1.status_code, r1.json()) == (r2.status_code, r2.json()) == (202, MSG)
    assert _comparable_headers(r1) == _comparable_headers(r2)
    async with engine.connect() as conn:
        n = (
            await conn.execute(
                text("SELECT count(*) FROM users WHERE lower(email) = 'race@x.io'")
            )
        ).scalar_one()
    assert n == 1


async def test_register_limit_is_configurable(client, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "REGISTER_PER_IP_LIMIT", 2)
    codes = [
        (await register(client, f"cfg{i}@x.io", "first-pass-1")).status_code
        for i in range(3)
    ]
    assert codes == [202, 202, 429]


@pytest.mark.parametrize("cf", ["​", "‮", "⁠", "﻿"])
@pytest.mark.parametrize("field", ["name", "email"])
async def test_register_rejects_unicode_format_characters_with_422(
    client, db_session, cf, field
):
    """Invisible / bidi-override characters (category Cf) can disguise a name or email."""
    body = {"name": "Ada", "email": "ada@x.io", "password": "first-pass-1"}
    body[field] = {"name": f"Ad{cf}a", "email": f"ad{cf}a@x.io"}[field]
    r = await client.post(URL, json=body)
    assert r.status_code == 422
    assert r.json()["code"] == "validation_failed"
    assert r.json()["errors"][0]["field"] == field
    assert await _count(db_session, "SELECT count(*) FROM users") == 0


@pytest.mark.parametrize(
    "name",
    [
        "Ma‌ria",  # ZWNJ: required for correct spelling in Persian and Indic scripts
        "Ada \U0001F468‍\U0001F469‍\U0001F467",  # emoji ZWJ sequence
        "Ada­Lovelace",  # soft hyphen
    ],
)
async def test_register_accepts_names_with_zwj_zwnj_or_soft_hyphen(client, db_session, name):
    r = await client.post(URL, json={"name": name, "email": "zw@x.io", "password": "first-pass-1"})
    assert r.status_code == 202
    assert await _count(db_session, "SELECT count(*) FROM users") == 1


@pytest.mark.parametrize(
    "cf", ["‎", "‏", "‪", "‮", "⁦", "⁩", "​", "⁠", "﻿"]
)
async def test_register_rejects_bidi_and_invisible_padding_in_names(client, db_session, cf):
    r = await client.post(
        URL, json={"name": f"Ad{cf}a", "email": "bidi@x.io", "password": "first-pass-1"}
    )
    assert r.status_code == 422
    assert r.json()["errors"][0]["field"] == "name"


@pytest.mark.parametrize("cf", ["‍", "‌", "­"])
async def test_register_still_rejects_every_format_character_in_emails(client, db_session, cf):
    r = await client.post(
        URL, json={"name": "Ada", "email": f"a{cf}da@x.io", "password": "first-pass-1"}
    )
    assert r.status_code == 422
    assert r.json()["errors"][0]["field"] == "email"
