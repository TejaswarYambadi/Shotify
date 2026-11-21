"""Task 5: change password, deletion request/cancel, and auth.public admin helpers."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.core.security import ip_fingerprint
from app.modules.auth import passwords, public

LOGIN = "/api/v1/auth/login"
ME = "/api/v1/me"
PASSWORD = "/api/v1/me/password"
DELETION = "/api/v1/me/deletion-request"
PW = "correct-pass-1"
NEW_PW = "brand-new-pass-2"


async def login(client, email, password=PW):
    return await client.post(LOGIN, json={"email": email, "password": password})


async def _scalar(db_session, sql: str, params: dict | None = None):
    return (await db_session.execute(text(sql), params or {})).scalar_one()


async def _user_id(db_session, email: str) -> uuid.UUID:
    return await _scalar(db_session, "SELECT id FROM users WHERE email = :e", {"e": email})


async def _two_sessions(client, email):
    """Log in twice; returns (first_token, second_token). Client holds the second."""
    first = (await login(client, email)).cookies["lf_session"]
    second = (await login(client, email)).cookies["lf_session"]
    return first, second


# --- change password -------------------------------------------------------


async def test_change_password_wrong_current_returns_422_field_error(
    client, db_session, make_user
):
    await make_user("cp@x.io")
    await login(client, "cp@x.io")
    r = await client.post(
        PASSWORD, json={"current_password": "nope-nope-1", "new_password": NEW_PW}
    )
    assert r.status_code == 422
    assert r.json()["errors"] == [{"field": "current_password", "message": "is incorrect"}]
    # Password unchanged.
    assert (await login(client, "cp@x.io")).status_code == 200


async def test_change_password_keeps_current_session_revokes_others(
    client, db_session, make_user
):
    await make_user("cp2@x.io")
    first, second = await _two_sessions(client, "cp2@x.io")
    r = await client.post(PASSWORD, json={"current_password": PW, "new_password": NEW_PW})
    assert r.status_code == 204
    assert await _scalar(db_session, "SELECT count(*) FROM sessions") == 1
    assert (await client.get(ME)).status_code == 200  # current (second) survives
    client.cookies.set("lf_session", first)
    assert (await client.get(ME)).status_code == 401
    # New password works, old one does not.
    client.cookies.clear()
    assert (await login(client, "cp2@x.io", NEW_PW)).status_code == 200
    assert (await login(client, "cp2@x.io", PW)).status_code == 401


@pytest.mark.parametrize("new", ["short", "x" * 129], ids=["too-short", "too-long"])
async def test_change_password_validates_new_password_length(client, make_user, new):
    await make_user("cp3@x.io")
    await login(client, "cp3@x.io")
    r = await client.post(PASSWORD, json={"current_password": PW, "new_password": new})
    assert r.status_code == 422


async def test_change_password_requires_login(client):
    r = await client.post(PASSWORD, json={"current_password": PW, "new_password": NEW_PW})
    assert r.status_code == 401


async def test_change_password_pending_deletion_user_forbidden(client, make_user):
    await make_user("cp4@x.io", status="pending_deletion")
    await login(client, "cp4@x.io")
    r = await client.post(PASSWORD, json={"current_password": PW, "new_password": NEW_PW})
    assert r.status_code == 403 and r.json()["code"] == "account_pending_deletion"


async def test_change_password_uses_async_hash_and_verify(client, make_user, monkeypatch):
    """Both Argon2 calls go through the off-loop async wrappers in passwords."""
    await make_user("cp5@x.io")
    await login(client, "cp5@x.io")
    calls = []
    real_verify, real_hash = passwords.verify_password, passwords.hash_password

    async def spy_verify(raw, hashed):
        calls.append("verify")
        return await real_verify(raw, hashed)

    async def spy_hash(raw):
        calls.append("hash")
        return await real_hash(raw)

    monkeypatch.setattr(passwords, "verify_password", spy_verify)
    monkeypatch.setattr(passwords, "hash_password", spy_hash)
    r = await client.post(PASSWORD, json={"current_password": PW, "new_password": NEW_PW})
    assert r.status_code == 204 and calls == ["verify", "hash"]


# --- deletion request / cancel --------------------------------------------


async def test_deletion_request_wrong_password_rejected_and_status_unchanged(
    client, db_session, make_user
):
    await make_user("del@x.io")
    await login(client, "del@x.io")
    r = await client.post(DELETION, json={"password": "wrong-pass-9"})
    assert r.status_code == 422
    assert r.json()["errors"] == [{"field": "password", "message": "is incorrect"}]
    assert await _scalar(db_session, "SELECT status FROM users") == "active"
    assert await _scalar(db_session, "SELECT count(*) FROM sessions") == 1


async def test_deletion_request_revokes_all_sessions_and_sets_pending(
    client, db_session, make_user
):
    await make_user("del2@x.io")
    await _two_sessions(client, "del2@x.io")
    r = await client.post(DELETION, json={"password": PW})
    assert r.status_code == 202
    assert await _scalar(db_session, "SELECT status FROM users") == "pending_deletion"
    assert (
        await _scalar(
            db_session,
            "SELECT abs(extract(epoch FROM now() - deletion_requested_at)) < 60 FROM users",
        )
        is True
    )
    assert await _scalar(db_session, "SELECT count(*) FROM sessions") == 0
    set_cookie = r.headers["set-cookie"]
    assert "lf_session=" in set_cookie and "Max-Age=0" in set_cookie
    assert (await client.get(ME)).status_code == 401


async def test_deletion_request_requires_login(client):
    assert (await client.post(DELETION, json={"password": PW})).status_code == 401


async def test_cancel_deletion_restores_active_status(client, db_session, make_user):
    await make_user("can@x.io", status="pending_deletion")
    await login(client, "can@x.io")
    r = await client.delete(DELETION)
    assert r.status_code == 204
    row = (
        await db_session.execute(text("SELECT status, deletion_requested_at FROM users"))
    ).one()
    assert row.status == "active" and row.deletion_requested_at is None
    me = await client.get(ME)
    assert me.json()["status"] == "active" and me.json()["deletion_scheduled_for"] is None


@pytest.mark.parametrize(
    "age",
    [timedelta(days=30), timedelta(days=30, seconds=1), timedelta(days=45)],
    ids=["exactly-30d", "30d+1s", "45d"],
)
async def test_cancel_deletion_refused_once_window_expired(client, db_session, make_user, age):
    """Spec 6.4: 30 days to cancel. Exactly 30 days is expired (same boundary as
    users_due_for_purge: deletion_requested_at <= now - 30d)."""
    await make_user("late@x.io", status="pending_deletion")
    await login(client, "late@x.io")
    # now() is the (shared) transaction timestamp, so the boundary is exact here
    await db_session.execute(
        text("UPDATE users SET deletion_requested_at = now() - CAST(:a AS interval)"),
        {"a": age},
    )
    r = await client.delete(DELETION)
    assert r.status_code == 403
    assert r.json()["code"] == "deletion_window_expired"
    assert await _scalar(db_session, "SELECT status FROM users") == "pending_deletion"
    # the restricted session still works for GET /me
    assert (await client.get(ME)).json()["status"] == "pending_deletion"


async def test_cancel_deletion_allowed_just_inside_window(client, db_session, make_user):
    await make_user("edge@x.io", status="pending_deletion")
    await login(client, "edge@x.io")
    await db_session.execute(
        text("UPDATE users SET deletion_requested_at = now() - interval '29 days 23:59:59'")
    )
    assert (await client.delete(DELETION)).status_code == 204
    assert await _scalar(db_session, "SELECT status FROM users") == "active"


async def test_cancel_deletion_when_not_pending_is_idempotent_204(
    client, db_session, make_user
):
    await make_user("can2@x.io")
    await login(client, "can2@x.io")
    assert (await client.delete(DELETION)).status_code == 204
    assert await _scalar(db_session, "SELECT status FROM users") == "active"


async def test_cancel_deletion_requires_login(client):
    assert (await client.delete(DELETION)).status_code == 401


# --- auth.public ------------------------------------------------------------


async def test_get_user_by_email_is_case_insensitive(db_session, make_user):
    await make_user("mixed@x.io")
    await db_session.execute(text("UPDATE users SET email = 'Mixed@X.io'"))
    u = await public.get_user_by_email(db_session, "MIXED@x.IO")
    assert u is not None and u.name == "Ada" and u.status == "active"
    assert await public.get_user_by_email(db_session, "none@x.io") is None


async def test_set_status_suspend_revokes_sessions_and_activate_restores(
    client, db_session, make_user
):
    await make_user("st@x.io")
    await login(client, "st@x.io")
    uid = await _user_id(db_session, "st@x.io")
    await public.set_status(db_session, uid, "suspended")
    assert await _scalar(db_session, "SELECT status FROM users") == "suspended"
    assert await _scalar(db_session, "SELECT count(*) FROM sessions") == 0
    await public.set_status(db_session, uid, "active")
    assert await _scalar(db_session, "SELECT status FROM users") == "active"


async def test_set_status_from_pending_clears_deletion_request(db_session, make_user):
    await make_user("st2@x.io", status="pending_deletion")
    uid = await _user_id(db_session, "st2@x.io")
    await public.set_status(db_session, uid, "suspended")
    row = (
        await db_session.execute(text("SELECT status, deletion_requested_at FROM users"))
    ).one()
    assert row.status == "suspended" and row.deletion_requested_at is None


async def test_revoke_all_sessions_returns_count(client, db_session, make_user):
    await make_user("rv@x.io")
    await _two_sessions(client, "rv@x.io")
    uid = await _user_id(db_session, "rv@x.io")
    assert await public.revoke_all_sessions(db_session, uid) == 2
    assert await public.revoke_all_sessions(db_session, uid) == 0


async def test_set_password_changes_login_credentials(client, db_session, make_user):
    await make_user("sp@x.io")
    uid = await _user_id(db_session, "sp@x.io")
    await public.set_password(db_session, uid, NEW_PW)
    assert (await login(client, "sp@x.io", PW)).status_code == 401
    assert (await login(client, "sp@x.io", NEW_PW)).status_code == 200


async def test_set_operator_and_count_operators(db_session, make_user):
    await make_user("op1@x.io")
    await make_user("op2@x.io")
    assert await public.count_operators(db_session) == 0
    a, b = await _user_id(db_session, "op1@x.io"), await _user_id(db_session, "op2@x.io")
    await public.set_operator(db_session, a, True)
    await public.set_operator(db_session, b, True)
    assert await public.count_operators(db_session) == 2
    await public.set_operator(db_session, a, False)
    assert await public.count_operators(db_session) == 1


async def test_users_due_for_purge_returns_only_30_day_old_requests(db_session, make_user):
    for email in ("old@x.io", "edge@x.io", "recent@x.io"):
        await make_user(email, status="pending_deletion")
    await make_user("active@x.io")
    now = datetime.now(timezone.utc)
    for email, age in (
        ("old@x.io", timedelta(days=45)),
        ("edge@x.io", timedelta(days=30)),
        ("recent@x.io", timedelta(days=29, hours=23)),
    ):
        await db_session.execute(
            text("UPDATE users SET deletion_requested_at = :t WHERE email = :e"),
            {"t": now - age, "e": email},
        )
    due = await public.users_due_for_purge(db_session, now)
    expected = {await _user_id(db_session, e) for e in ("old@x.io", "edge@x.io")}
    assert set(due) == expected


async def test_purge_user_deletes_user_and_sessions(client, db_session, make_user):
    await make_user("pg@x.io")
    await make_user("keep@x.io")
    await login(client, "pg@x.io")
    await public.purge_user(db_session, await _user_id(db_session, "pg@x.io"))
    assert await _scalar(db_session, "SELECT count(*) FROM users WHERE email='pg@x.io'") == 0
    assert await _scalar(db_session, "SELECT count(*) FROM users") == 1
    assert await _scalar(db_session, "SELECT count(*) FROM sessions") == 0


async def test_delete_expired_removes_expired_sessions_and_old_attempts(
    client, db_session, make_user
):
    await make_user("ex@x.io")
    await _two_sessions(client, "ex@x.io")
    await db_session.execute(
        text(
            "UPDATE sessions SET expires_at = now() - interval '1 second' WHERE token_hash = "
            "(SELECT token_hash FROM sessions ORDER BY token_hash LIMIT 1)"
        )
    )
    ip = ip_fingerprint("203.0.113.9")
    for age in ("25 hours", "23 hours"):
        await db_session.execute(
            text(
                "INSERT INTO auth_attempts (kind, email_lower, ip_hmac, outcome, attempted_at) "
                f"VALUES ('login', 'a@x.io', :ip, 'failed', now() - interval '{age}')"
            ),
            {"ip": ip},
        )
    # 1 expired session + 1 stale attempt (the 2 logins' attempt rows are fresh).
    removed = await public.delete_expired(db_session, datetime.now(timezone.utc))
    assert removed == 2
    assert await _scalar(db_session, "SELECT count(*) FROM sessions") == 1
    assert (
        await _scalar(
            db_session,
            "SELECT count(*) FROM auth_attempts WHERE attempted_at < now() - interval '24 hours'",
        )
        == 0
    )


# --- R6: public mutators never commit; the caller owns the transaction -----

_STALE = timedelta(days=40)


async def _snapshot(db_session) -> tuple:
    users = (
        await db_session.execute(
            text(
                "SELECT email, status, is_operator, password_hash, deletion_requested_at "
                "FROM users ORDER BY email"
            )
        )
    ).all()
    sessions = await _scalar(db_session, "SELECT count(*) FROM sessions")
    attempts = await _scalar(db_session, "SELECT count(*) FROM auth_attempts")
    return tuple(tuple(r) for r in users), sessions, attempts


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s, uid: public.set_status(s, uid, "suspended"),
        lambda s, uid: public.revoke_all_sessions(s, uid),
        lambda s, uid: public.set_password(s, uid, NEW_PW),
        lambda s, uid: public.set_operator(s, uid, True),
        lambda s, uid: public.purge_user(s, uid),
        lambda s, uid: public.delete_expired(s, datetime.now(timezone.utc) + _STALE),
    ],
    ids=[
        "set_status",
        "revoke_all_sessions",
        "set_password",
        "set_operator",
        "purge_user",
        "delete_expired",
    ],
)
async def test_public_mutators_do_not_commit_so_caller_rollback_undoes_them(
    client, db_session, make_user, mutate
):
    await make_user("rb@x.io")
    await login(client, "rb@x.io")  # leaves a session and an attempt row
    uid = await _user_id(db_session, "rb@x.io")
    await db_session.commit()  # setup is durable; anything after is the caller's txn
    before = await _snapshot(db_session)

    await mutate(db_session, uid)
    assert await _snapshot(db_session) != before  # the change happened in-transaction
    await db_session.rollback()

    assert await _snapshot(db_session) == before


async def test_composite_admin_change_is_atomic_when_caller_rolls_back(
    client, db_session, make_user
):
    """set_password + revoke_all_sessions in one caller transaction: all or nothing."""
    await make_user("at@x.io")
    await login(client, "at@x.io")
    uid = await _user_id(db_session, "at@x.io")
    await db_session.commit()
    before = await _snapshot(db_session)
    await public.set_password(db_session, uid, NEW_PW)
    await public.revoke_all_sessions(db_session, uid)
    await db_session.rollback()
    assert await _snapshot(db_session) == before


# --- current-password check limiter (Task 16a item 10) ------------------------------


def _change(client, current: str):
    return client.post(PASSWORD, json={"current_password": current, "new_password": NEW_PW})


@pytest.fixture
def verify_calls(monkeypatch):
    calls: list[str] = []
    real = passwords.verify_password

    async def spy(raw: str, hashed: str) -> bool:
        calls.append(raw)
        return await real(raw, hashed)

    monkeypatch.setattr(passwords, "verify_password", spy)
    return calls


async def test_sixth_wrong_current_password_returns_429_without_argon2(
    client, db_session, make_user, verify_calls
):
    await make_user("pc@x.io")
    await login(client, "pc@x.io")
    verify_calls.clear()
    for i in range(5):
        assert (await _change(client, f"wrong-{i}")).status_code == 422
    r = await _change(client, PW)  # even the right password is blocked now
    assert r.status_code == 429
    assert r.json()["code"] == "rate_limited"
    assert 1 <= int(r.headers["Retry-After"]) <= 900
    assert len(verify_calls) == 5


async def test_change_password_and_deletion_request_share_the_budget(
    client, db_session, make_user
):
    await make_user("pc2@x.io")
    await login(client, "pc2@x.io")
    for i in range(3):
        assert (await _change(client, f"wrong-{i}")).status_code == 422
    for i in range(2):
        r = await client.post(DELETION, json={"password": f"wrong-{i}"})
        assert r.status_code == 422
    assert (await client.post(DELETION, json={"password": PW})).status_code == 429
    assert await _scalar(db_session, "SELECT status FROM users") == "active"


async def test_correct_current_password_not_blocked_below_the_limit(
    client, db_session, make_user
):
    await make_user("pc3@x.io")
    await login(client, "pc3@x.io")
    for i in range(4):
        assert (await _change(client, f"wrong-{i}")).status_code == 422
    assert (await _change(client, PW)).status_code == 204
    # Successful checks do not count: 4 failed + 1 succeeded, one more failure allowed.
    r = await client.post(
        PASSWORD, json={"current_password": "wrong-x", "new_password": "another-pass-3"}
    )
    assert r.status_code == 422
    assert (
        await client.post(
            PASSWORD, json={"current_password": NEW_PW, "new_password": "another-pass-3"}
        )
    ).status_code == 429


async def test_password_check_limit_is_per_user_and_configurable(
    client, db_session, make_user, monkeypatch
):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "ACCOUNT_PASSWORD_CHECK_PER_USER_LIMIT", 2)
    await make_user("pc4@x.io")
    await make_user("pc5@x.io")
    await login(client, "pc4@x.io")
    codes = [(await _change(client, "wrong-1")).status_code for _ in range(3)]
    assert codes == [422, 422, 429]
    await login(client, "pc5@x.io")  # another user has their own budget
    assert (await _change(client, "wrong-1")).status_code == 422


async def test_blocked_password_checks_leave_no_attempt_rows(client, db_session, make_user):
    await make_user("pc6@x.io")
    await login(client, "pc6@x.io")
    for _ in range(8):
        await _change(client, "wrong-1")
    n = await _scalar(
        db_session,
        "SELECT count(*) FROM auth_attempts WHERE kind = 'password_check' AND outcome = 'failed'",
    )
    assert n == 5


@pytest.mark.committed
async def test_concurrent_wrong_current_password_burst_is_bounded(
    committed_client, engine, verify_calls
):
    import asyncio

    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO users (name, email, password_hash) VALUES ('Ada', :e, :h)"),
            {"e": "burst-pc@x.io", "h": await passwords.hash_password(PW)},
        )
    assert (await login(committed_client, "burst-pc@x.io")).status_code == 200
    verify_calls.clear()
    results = await asyncio.gather(*(_change(committed_client, f"wrong-{i}") for i in range(12)))
    codes = [r.status_code for r in results]
    assert set(codes) <= {422, 429}
    assert len(verify_calls) <= 5 and codes.count(422) == len(verify_calls)
    assert codes.count(429) >= 7
