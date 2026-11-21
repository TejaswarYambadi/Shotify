"""Task 4: login, logout, sessions and the current-user guards."""

import asyncio
from http.cookies import SimpleCookie

import pytest
from sqlalchemy import text

from app.core.config import get_settings
from app.core.security import sha256_bytes
from app.modules.auth import passwords

LOGIN = "/api/v1/auth/login"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/me"
GENERIC = "Invalid email or password"
PW = "correct-pass-1"


async def login(client, email, password=PW, headers=None):
    return await client.post(
        LOGIN, json={"email": email, "password": password}, headers=headers
    )


def _cookie(r) -> SimpleCookie:
    c = SimpleCookie()
    c.load(r.headers["set-cookie"])
    return c


def _body_without_request_id(r) -> dict:
    return {k: v for k, v in r.json().items() if k != "request_id"}


def _comparable_headers(r) -> dict[str, str]:
    return {
        k: v
        for k, v in r.headers.items()
        if k.lower() not in ("x-request-id", "content-length")
    }


def _assert_cookie_cleared(r) -> None:
    """The clearing cookie must carry the same attributes as the one set at login."""
    morsel = _cookie(r)["lf_session"]
    assert morsel.value == "" and int(morsel["max-age"]) == 0
    assert morsel["path"] == "/"
    assert morsel["httponly"] is True or morsel["httponly"] == "True"
    assert morsel["samesite"].lower() == "lax"


async def _scalar(db_session, sql: str, params: dict | None = None):
    return (await db_session.execute(text(sql), params or {})).scalar_one()


@pytest.fixture
def spy_verify(monkeypatch):
    calls: list[tuple[str, str]] = []
    real = passwords.verify_password

    async def spy(raw: str, hashed: str) -> bool:
        calls.append((raw, hashed))
        return await real(raw, hashed)

    monkeypatch.setattr(passwords, "verify_password", spy)
    return calls


# --- login -----------------------------------------------------------------


async def test_login_success_sets_httponly_samesite_lax_cookie(client, make_user):
    await make_user("ok@x.io")
    r = await login(client, "ok@x.io")
    assert r.status_code == 200
    body = r.json()
    assert body["email"] == "ok@x.io" and body["name"] == "Ada"
    assert body["status"] == "active" and body["deletion_scheduled_for"] is None
    assert set(body) == {"id", "name", "email", "status", "deletion_scheduled_for"}

    morsel = _cookie(r)["lf_session"]
    assert len(morsel.value) >= 43  # token_urlsafe(32)
    assert morsel["httponly"] is True
    assert morsel["samesite"].lower() == "lax"
    assert morsel["path"] == "/"
    assert not morsel["secure"]  # COOKIE_SECURE defaults to False in tests
    assert int(morsel["max-age"]) == 30 * 24 * 3600


async def test_login_cookie_secure_follows_setting(client, make_user, monkeypatch):
    monkeypatch.setattr(get_settings(), "COOKIE_SECURE", True)
    await make_user("sec@x.io")
    r = await login(client, "sec@x.io")
    assert _cookie(r)["lf_session"]["secure"] is True


async def test_login_wrong_password_and_unknown_email_return_same_401_body(
    client, make_user
):
    await make_user("known@x.io")
    r1 = await login(client, "known@x.io", "wrong-pass-99")
    r2 = await login(client, "nobody@x.io", "wrong-pass-99")
    assert r1.status_code == r2.status_code == 401
    assert r1.json()["detail"] == r2.json()["detail"] == GENERIC
    assert _body_without_request_id(r1) == _body_without_request_id(r2)
    assert _comparable_headers(r1) == _comparable_headers(r2)
    assert "set-cookie" not in r1.headers and "set-cookie" not in r2.headers


async def test_login_unknown_email_still_runs_argon2_verify(client, spy_verify):
    r = await login(client, "ghost@x.io", "whatever-pass")
    assert r.status_code == 401
    assert spy_verify == [("whatever-pass", passwords.DUMMY_HASH)]


async def test_login_known_email_verifies_against_stored_hash(
    client, make_user, spy_verify
):
    await make_user("k@x.io")
    await login(client, "k@x.io", "nope-nope-1")
    assert len(spy_verify) == 1 and spy_verify[0][1] != passwords.DUMMY_HASH


@pytest.mark.parametrize("password", [PW, "wrong-pass-99"])
async def test_login_suspended_user_gets_same_generic_401(
    client, make_user, spy_verify, password
):
    await make_user("susp@x.io", status="suspended")
    r_susp = await login(client, "susp@x.io", password)
    r_unknown = await login(client, "nobody@x.io", password)
    assert r_susp.status_code == 401
    assert _body_without_request_id(r_susp) == _body_without_request_id(r_unknown)
    assert _comparable_headers(r_susp) == _comparable_headers(r_unknown)
    assert "set-cookie" not in r_susp.headers
    assert len(spy_verify) == 2  # Argon2 runs for both: same timing profile


async def test_login_email_is_case_and_whitespace_insensitive(client, make_user):
    await make_user("mixed@x.io")
    r = await login(client, "  MiXeD@X.IO ")
    assert r.status_code == 200
    assert r.json()["email"] == "mixed@x.io"


async def test_login_matches_legacy_mixed_case_stored_email(client, db_session, make_user):
    """Lookup uses lower(email), the same expression as users_email_lower_uq."""
    await make_user("Legacy.Case@X.io")
    assert (await login(client, "legacy.case@x.io")).status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {"email": "a@x.io"},
        {"password": PW},
        {"email": "a@x.io", "password": "p" * 129},
        {"email": "a\u0000@x.io", "password": PW},
    ],
)
async def test_login_rejects_malformed_body_with_422(client, spy_verify, body):
    r = await client.post(LOGIN, json=body)
    assert r.status_code == 422
    assert spy_verify == []


async def test_login_requires_matching_origin(client, make_user):
    await make_user("o@x.io")
    r = await login(client, "o@x.io", headers={"Origin": "https://evil.test"})
    assert r.status_code == 403


async def test_login_never_logs_password_token_or_ip(client, make_user, log_buffer):
    await make_user("log@x.io", password="very-secret-pw-9")
    r = await login(
        client, "log@x.io", "very-secret-pw-9", headers={"X-Real-IP": "203.0.113.77"}
    )
    token = r.cookies["lf_session"]
    await client.get(ME)
    logs = log_buffer.getvalue()
    assert logs
    for secret in ("very-secret-pw-9", token, "203.0.113.77"):
        assert secret not in logs


# --- rate limits -----------------------------------------------------------


async def test_sixth_failed_login_for_email_within_15min_returns_429(
    client, make_user, spy_verify
):
    await make_user("rl@x.io")
    for i in range(5):
        assert (await login(client, "rl@x.io", f"bad-pass-{i}")).status_code == 401
    # Even the right password, from another IP, is blocked for this email...
    r = await login(client, "rl@x.io", PW, headers={"X-Real-IP": "198.51.100.9"})
    assert r.status_code == 429
    assert r.json()["code"] == "rate_limited"
    assert 1 <= int(r.headers["Retry-After"]) <= 900
    assert len(spy_verify) == 5  # ...and no Argon2 work was done for it.


async def test_email_limit_is_existence_blind(client, make_user):
    """Unknown and known emails hit the limit at exactly the same attempt."""
    await make_user("exists@x.io")
    for email in ("exists@x.io", "missing@x.io"):
        codes = [
            (
                await login(
                    client, email, "bad-pass-1", headers={"X-Real-IP": f"10.0.0.{i}"}
                )
            ).status_code
            for i in range(6)
        ]
        assert codes == [401] * 5 + [429], email


async def test_successful_logins_do_not_count_toward_limit(client, make_user):
    await make_user("good@x.io")
    for _ in range(4):
        await login(client, "good@x.io", "bad-pass-1")
    for _ in range(3):
        assert (await login(client, "good@x.io")).status_code == 200
    assert (await login(client, "good@x.io", "bad-pass-1")).status_code == 401
    assert (await login(client, "good@x.io")).status_code == 429


async def test_email_limit_window_is_15_minutes(client, db_session, make_user):
    await make_user("w@x.io")
    for _ in range(5):
        await login(client, "w@x.io", "bad-pass-1")
    await db_session.execute(
        text("UPDATE auth_attempts SET attempted_at = now() - interval '16 minutes'")
    )
    assert (await login(client, "w@x.io")).status_code == 200


async def test_rate_limited_attempts_do_not_extend_the_lockout(
    client, db_session, make_user
):
    """Blocked attempts are not stored as failures, so Retry-After stays honest."""
    await make_user("ext@x.io")
    for _ in range(5):
        await login(client, "ext@x.io", "bad-pass-1")
    for _ in range(3):
        assert (await login(client, "ext@x.io", "bad-pass-1")).status_code == 429
    assert (
        await _scalar(db_session, "SELECT count(*) FROM auth_attempts WHERE kind='login'")
        == 5
    )


async def test_twenty_first_failed_login_per_ip_returns_429(client, spy_verify):
    for i in range(20):
        assert (await login(client, f"ip{i}@x.io", "bad-pass-1")).status_code == 401
    r = await login(client, "fresh@x.io", "bad-pass-1")
    assert r.status_code == 429
    assert 1 <= int(r.headers["Retry-After"]) <= 900
    other_ip = await login(
        client, "fresh@x.io", "bad-pass-1", headers={"X-Real-IP": "198.51.100.7"}
    )
    assert other_ip.status_code == 401
    assert len(spy_verify) == 21


async def test_login_limits_are_configurable(client, make_user, monkeypatch):
    monkeypatch.setattr(get_settings(), "LOGIN_FAILED_PER_EMAIL_LIMIT", 2)
    await make_user("cfg@x.io")
    codes = [(await login(client, "cfg@x.io", "bad-pass-1")).status_code for _ in range(3)]
    assert codes == [401, 401, 429]


async def test_login_attempt_counted_even_if_request_fails_after_check(
    client, make_user, monkeypatch
):
    await make_user("boom@x.io")

    async def boom(raw: str, hashed: str) -> bool:
        raise RuntimeError("simulated failure after the limit check")

    monkeypatch.setattr(passwords, "verify_password", boom)
    for _ in range(5):
        assert (await login(client, "boom@x.io", "bad-pass-1")).status_code == 500
    monkeypatch.undo()
    assert (await login(client, "boom@x.io")).status_code == 429


async def _insert_committed_user(engine, email: str, password: str = PW) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO users (name, email, password_hash) VALUES ('Ada', :e, :h)"),
            {"e": email, "h": await passwords.hash_password(password)},
        )


async def _attempt_outcomes(engine) -> dict[str, int]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT outcome, count(*) FROM auth_attempts WHERE kind='login' "
                "GROUP BY outcome"
            )
        )
        return {outcome: n for outcome, n in rows}


@pytest.mark.committed
async def test_concurrent_failed_login_burst_cannot_exceed_email_limit(
    committed_client, engine, spy_verify
):
    """12 concurrent WRONG passwords for one email: at most 5 ever reach Argon2."""
    await _insert_committed_user(engine, "burst@x.io")
    results = await asyncio.gather(
        *(login(committed_client, "burst@x.io", f"bad-pass-{i}") for i in range(12))
    )
    codes = [r.status_code for r in results]
    assert set(codes) <= {401, 429}
    assert len(spy_verify) <= 5
    assert codes.count(401) == len(spy_verify)
    assert codes.count(429) >= 7
    assert all(1 <= int(r.headers["Retry-After"]) <= 900 for r in results if r.status_code == 429)
    # Blocked attempts leave no row; every verified one is a completed failure.
    assert await _attempt_outcomes(engine) == {"failed": codes.count(401)}


@pytest.mark.committed
async def test_concurrent_correct_logins_for_one_user_all_succeed(
    committed_client, engine
):
    """Task 15 defect: a user's own in-flight logins must not count as failures."""
    await _insert_committed_user(engine, "many@x.io")
    results = await asyncio.gather(*(login(committed_client, "many@x.io") for _ in range(10)))
    assert [r.status_code for r in results] == [200] * 10
    assert await _attempt_outcomes(engine) == {"succeeded": 10}


@pytest.mark.committed
async def test_concurrent_wrong_logins_across_emails_bounded_by_ip_limit(
    committed_client, engine, spy_verify
):
    """The per-IP limit (20) also holds against a concurrent burst over many emails."""
    results = await asyncio.gather(
        *(login(committed_client, f"spray{i}@x.io", "bad-pass-1") for i in range(26))
    )
    codes = [r.status_code for r in results]
    assert set(codes) <= {401, 429}
    assert len(spy_verify) <= 20
    assert codes.count(401) == len(spy_verify)
    assert codes.count(429) >= 6


@pytest.mark.committed
async def test_login_waiting_too_long_for_the_email_lock_returns_429(
    committed_client, engine, monkeypatch, spy_verify
):
    """A login queued behind a held per-email lock gives up with 429, never hangs."""
    from app.modules.auth import repository as auth_repository
    from app.modules.auth import service as auth_service

    monkeypatch.setattr(auth_service, "LOGIN_LOCK_TIMEOUT_MS", 200)
    async with engine.connect() as holder:
        await holder.begin()
        await auth_repository.lock_login_email(holder, "held@x.io", timeout_ms=1000)
        r = await login(committed_client, "held@x.io", "bad-pass-1")
        await holder.rollback()
    assert r.status_code == 429
    assert r.json()["code"] == "login_busy"
    assert "failed" not in r.json()["detail"].lower()
    assert r.headers["Retry-After"] == "1"  # the 200 ms lock timeout, in whole seconds (ceil)
    assert spy_verify == []
    assert await _attempt_outcomes(engine) == {}  # the blocked attempt left no row


def test_login_busy_retry_after_is_the_lock_timeout_in_whole_seconds(monkeypatch):
    from app.modules.auth import service as auth_service

    monkeypatch.setattr(auth_service, "LOGIN_LOCK_TIMEOUT_MS", 5_000)
    assert auth_service._login_busy().retry_after_seconds == 5
    monkeypatch.setattr(auth_service, "LOGIN_LOCK_TIMEOUT_MS", 2_500)
    assert auth_service._login_busy().retry_after_seconds == 3


@pytest.mark.committed
async def test_login_waiting_too_long_for_a_worker_slot_returns_login_busy(
    committed_client, engine, monkeypatch, spy_verify
):
    """All per-worker login slots taken: give up with 429 login_busy, hold no connection."""
    from app.modules.auth import service as auth_service

    monkeypatch.setattr(get_settings(), "LOGIN_MAX_CONCURRENT_PER_WORKER", 1)
    monkeypatch.setattr(auth_service, "LOGIN_LOCK_TIMEOUT_MS", 200)
    slots = auth_service._login_semaphore()
    await slots.acquire()  # occupy the only slot
    try:
        r = await login(committed_client, "slot@x.io", "bad-pass-1")
    finally:
        slots.release()
    assert r.status_code == 429 and r.json()["code"] == "login_busy"
    assert r.headers["Retry-After"] == "1"
    assert spy_verify == []
    assert await _attempt_outcomes(engine) == {}


def test_login_concurrency_defaults_to_half_the_pool(monkeypatch):
    from app.modules.auth import service as auth_service

    settings = get_settings()
    monkeypatch.setattr(settings, "LOGIN_MAX_CONCURRENT_PER_WORKER", None)
    monkeypatch.setattr(settings, "DB_POOL_SIZE", 5)
    assert auth_service._login_slot_count() == 2
    monkeypatch.setattr(settings, "DB_POOL_SIZE", 1)
    assert auth_service._login_slot_count() == 1
    monkeypatch.setattr(settings, "LOGIN_MAX_CONCURRENT_PER_WORKER", 4)
    assert auth_service._login_slot_count() == 4


@pytest.mark.committed
async def test_concurrent_correct_logins_cannot_starve_the_redirect_pool(
    committed_client, engine, monkeypatch
):
    """Review finding (16a fix 1): logins hold a pooled connection through the lock
    wait and Argon2, so they must be capped per worker or redirects starve.

    Tiny shared pool (2 connections, 0.5 s checkout timeout), Argon2 slowed to 1 s,
    4 concurrent CORRECT logins for one account: a redirect issued meanwhile must
    still get a connection (302, not 503), and every login must still succeed.
    """
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.core.db import get_session
    from tests.conftest import TEST_URL

    monkeypatch.setattr(get_settings(), "LOGIN_MAX_CONCURRENT_PER_WORKER", 1)
    await _insert_committed_user(engine, "busy@x.io")
    async with engine.begin() as conn:
        owner = (await conn.execute(text("SELECT id FROM users"))).scalar_one()
        await conn.execute(text("INSERT INTO short_codes (code) VALUES ('starve')"))
        await conn.execute(
            text(
                "INSERT INTO links (owner_id, code, is_custom_alias, destination_url) "
                "VALUES (:o, 'starve', false, 'https://example.com/')"
            ),
            {"o": owner},
        )

    real_verify = passwords.verify_password

    async def slow_verify(raw: str, hashed: str) -> bool:
        await asyncio.sleep(1.0)  # slow Argon2 (or a backed-up thread pool): > pool timeout
        return await real_verify(raw, hashed)

    monkeypatch.setattr(passwords, "verify_password", slow_verify)
    tiny = create_async_engine(TEST_URL, pool_size=2, max_overflow=0, pool_timeout=0.5)
    maker = async_sessionmaker(tiny, expire_on_commit=False)

    async def _override():
        async with maker() as s:
            yield s

    committed_client.app.dependency_overrides[get_session] = _override
    try:
        logins = [
            asyncio.create_task(login(committed_client, "busy@x.io")) for _ in range(4)
        ]
        await asyncio.sleep(0.3)  # logins are now queued on the lock / in Argon2
        redirect = await committed_client.get("/starve", follow_redirects=False)
        results = await asyncio.gather(*logins)
    finally:
        await tiny.dispose()
    assert redirect.status_code == 302
    # Without the cap all pooled connections stay held (lock waiter + 1 s Argon2)
    # past the 0.5 s checkout timeout, and the redirect gets 503.
    assert [r.status_code for r in results] == [200] * 4


# --- sessions --------------------------------------------------------------


async def test_session_token_stored_only_as_sha256(client, db_session, make_user):
    await make_user("tok@x.io")
    r = await login(client, "tok@x.io")
    token = r.cookies["lf_session"]
    rows = (
        await db_session.execute(
            text("SELECT token_hash, expires_at - created_at FROM sessions")
        )
    ).all()
    assert len(rows) == 1
    token_hash, lifetime = rows[0]
    assert bytes(token_hash) == sha256_bytes(token)
    assert lifetime.days == 30
    dump = await _scalar(db_session, "SELECT (SELECT json_agg(s) FROM sessions s)::text")
    assert token not in dump
    assert token.encode().hex() not in dump


async def test_me_returns_current_user(client, make_user):
    await make_user("me@x.io", name="Grace")
    await login(client, "me@x.io")
    r = await client.get(ME)
    assert r.status_code == 200
    assert r.json()["name"] == "Grace" and r.json()["email"] == "me@x.io"


@pytest.mark.parametrize(
    "cookie", [None, "", "not-a-real-token", "x" * 5000], ids=["none", "empty", "bogus", "huge"]
)
async def test_me_without_valid_session_returns_401(client, cookie):
    if cookie is not None:
        client.cookies.set("lf_session", cookie)
    r = await client.get(ME)
    assert r.status_code == 401
    assert r.json()["code"] == "not_authenticated"


async def test_logout_deletes_session_and_later_requests_get_401(
    client, db_session, make_user
):
    await make_user("out@x.io")
    r = await login(client, "out@x.io")
    token = r.cookies["lf_session"]
    r = await client.post(LOGOUT)
    assert r.status_code == 204
    _assert_cookie_cleared(r)
    assert await _scalar(db_session, "SELECT count(*) FROM sessions") == 0
    # Replaying the old cookie no longer works.
    client.cookies.set("lf_session", token)
    assert (await client.get(ME)).status_code == 401
    # Logout is idempotent: a dead cookie still gets 204 and is cleared.
    r = await client.post(LOGOUT)
    assert r.status_code == 204
    _assert_cookie_cleared(r)


@pytest.mark.parametrize("cookie", [None, "bogus-token", "x" * 5000], ids=["none", "bogus", "huge"])
async def test_logout_without_valid_session_is_204_and_clears_cookie(client, cookie):
    if cookie is not None:
        client.cookies.set("lf_session", cookie)
    r = await client.post(LOGOUT)
    assert r.status_code == 204
    _assert_cookie_cleared(r)


async def test_logout_with_expired_session_deletes_row_and_clears_cookie(
    client, db_session, make_user
):
    await make_user("exp@x.io")
    await login(client, "exp@x.io")
    await db_session.execute(
        text("UPDATE sessions SET expires_at = now() - interval '1 second'")
    )
    r = await client.post(LOGOUT)
    assert r.status_code == 204
    _assert_cookie_cleared(r)
    assert await _scalar(db_session, "SELECT count(*) FROM sessions") == 0


async def test_logout_only_revokes_the_current_session(client, db_session, make_user):
    await make_user("two@x.io")
    first = (await login(client, "two@x.io")).cookies["lf_session"]
    await login(client, "two@x.io")  # second session; now the client's cookie
    await client.post(LOGOUT)
    assert await _scalar(db_session, "SELECT count(*) FROM sessions") == 1
    client.cookies.set("lf_session", first)
    assert (await client.get(ME)).status_code == 200


@pytest.mark.parametrize(
    "aging_sql",
    [
        # idle: last activity more than 7 days ago
        "UPDATE sessions SET last_seen_at = now() - interval '7 days 1 minute'",
        # absolute: 30-day lifetime is over, even though recently active
        "UPDATE sessions SET created_at = now() - interval '30 days', "
        "expires_at = now() - interval '1 second', last_seen_at = now()",
    ],
)
async def test_session_idle_7d_or_absolute_30d_is_rejected(
    client, db_session, make_user, aging_sql
):
    await make_user("old@x.io")
    await login(client, "old@x.io")
    await db_session.execute(text(aging_sql))
    r = await client.get(ME)
    assert r.status_code == 401 and r.json()["code"] == "not_authenticated"
    assert await _scalar(db_session, "SELECT count(*) FROM sessions") == 0


async def test_session_idle_just_under_7d_is_accepted(client, db_session, make_user):
    await make_user("fine@x.io")
    await login(client, "fine@x.io")
    await db_session.execute(
        text("UPDATE sessions SET last_seen_at = now() - interval '6 days 23 hours'")
    )
    assert (await client.get(ME)).status_code == 200


async def test_last_seen_written_at_most_every_5_minutes(client, db_session, make_user):
    await make_user("seen@x.io")
    await login(client, "seen@x.io")

    await db_session.execute(
        text("UPDATE sessions SET last_seen_at = now() - interval '4 minutes'")
    )
    assert (await client.get(ME)).status_code == 200
    assert await _scalar(
        db_session, "SELECT last_seen_at = now() - interval '4 minutes' FROM sessions"
    )

    await db_session.execute(
        text("UPDATE sessions SET last_seen_at = now() - interval '6 minutes'")
    )
    assert (await client.get(ME)).status_code == 200
    assert await _scalar(db_session, "SELECT last_seen_at = now() FROM sessions")


async def test_session_of_suspended_user_is_rejected(client, db_session, make_user):
    await make_user("later-susp@x.io")
    await login(client, "later-susp@x.io")
    await db_session.execute(text("UPDATE users SET status = 'suspended'"))
    assert (await client.get(ME)).status_code == 401


# --- guards / A1 restricted session ----------------------------------------


async def test_links_stub_requires_login(client, make_user):
    r = await client.get("/api/v1/links")
    assert r.status_code == 401 and r.json()["code"] == "not_authenticated"
    await make_user("act@x.io")
    await login(client, "act@x.io")
    r = await client.get("/api/v1/links")
    assert r.status_code == 200
    assert r.json() == {"items": [], "next_cursor": None}


async def test_pending_deletion_user_can_login_and_read_me_only(
    client, db_session, make_user
):  # A1
    await make_user("pend@x.io", status="pending_deletion")
    r = await login(client, "pend@x.io")
    assert r.status_code == 200
    assert r.json()["status"] == "pending_deletion"

    me = await client.get("/api/v1/me")
    assert me.status_code == 200
    expected = await _scalar(
        db_session,
        "SELECT to_char((deletion_requested_at + interval '30 days') AT TIME ZONE 'UTC',"
        " 'YYYY-MM-DD') FROM users",
    )
    assert me.json()["deletion_scheduled_for"].startswith(expected)

    links = await client.get("/api/v1/links")
    assert links.status_code == 403
    assert links.json()["code"] == "account_pending_deletion"

    assert (await client.post(LOGOUT)).status_code == 204


async def test_public_guards_pending_vs_active(client, make_user):
    """auth.public guards: allow_pending admits A1 users, require_user does not."""
    from fastapi import Depends

    from app.modules.auth.public import (
        CurrentUser,
        require_user,
        require_user_allow_pending,
    )

    async def lenient(u: CurrentUser = Depends(require_user_allow_pending)):
        return {"status": u.status, "is_operator": u.is_operator}

    async def strict(u: CurrentUser = Depends(require_user)):
        return {"status": u.status}

    client.app.add_api_route("/t/lenient", lenient)
    client.app.add_api_route("/t/strict", strict)

    assert (await client.get("/t/lenient")).status_code == 401
    await make_user("g@x.io", status="pending_deletion")
    await login(client, "g@x.io")
    r = await client.get("/t/lenient")
    assert r.status_code == 200
    assert r.json() == {"status": "pending_deletion", "is_operator": False}
    assert (await client.get("/t/strict")).json()["code"] == "account_pending_deletion"
