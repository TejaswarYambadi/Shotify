"""Auth business rules. No FastAPI here; SQL lives in the repository."""

import asyncio
import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import Forbidden, RateLimited, Unauthenticated, ValidationFailed
from app.core.security import ip_fingerprint, new_session_token, sha256_bytes
from app.modules.auth import passwords
from app.modules.auth.models import User
from app.modules.auth.repository import LOCK_NOT_AVAILABLE, AttemptWindow, AuthRepository
from app.modules.auth.schemas import ChangePasswordIn, DeletionRequestIn, LoginIn, RegisterIn

# Spec 9.1 session rules (fixed by the spec, so constants rather than settings).
SESSION_COOKIE = "lf_session"
SESSION_LIFETIME = timedelta(days=30)  # absolute, from login
SESSION_IDLE_LIMIT = timedelta(days=7)  # measured from last_seen_at
LAST_SEEN_WRITE_INTERVAL = timedelta(minutes=5)
# A1 / 6.4: pending-deletion accounts are purged 30 days after the request.
DELETION_GRACE = timedelta(days=30)
# Retention (spec 6.4): auth attempts are kept 24 hours.
ATTEMPT_RETENTION = timedelta(hours=24)
# Longer than any real token (token_urlsafe(32) is 43 chars); bounds hashing input.
_MAX_TOKEN_LEN = 256

LOGIN_FAILED_DETAIL = "Invalid email or password"
# Max wait for a worker login slot, and again for the per-email login lock (a
# lock waiter holds a pooled connection, so the wait must stay short).
LOGIN_LOCK_TIMEOUT_MS = 5_000

# Used when the client address is unknown, so such requests still share a bucket.
_UNKNOWN_IP = "unknown"


@dataclass(frozen=True, slots=True)
class CurrentUser:
    id: uuid.UUID
    name: str
    email: str
    status: str
    is_operator: bool


@dataclass(frozen=True, slots=True)
class AuthContext:
    """A validated session: who it belongs to and which session row it is."""

    user: CurrentUser
    token_hash: bytes
    deletion_requested_at: datetime | None

    @property
    def deletion_scheduled_for(self) -> datetime | None:
        if self.deletion_requested_at is None:
            return None
        return self.deletion_requested_at + DELETION_GRACE


@dataclass(frozen=True, slots=True)
class LoginResult:
    token: str  # raw cookie value: handed to the client once, never stored or logged
    context: AuthContext


def _context(user: User, token_hash: bytes) -> AuthContext:
    return AuthContext(
        user=CurrentUser(
            id=user.id,
            name=user.name,
            email=user.email,
            status=user.status,
            is_operator=user.is_operator,
        ),
        token_hash=token_hash,
        deletion_requested_at=user.deletion_requested_at,
    )


def _retry_after(window: AttemptWindow, length: timedelta) -> int:
    retry = length.total_seconds()
    if window.oldest is not None:
        retry = ((window.oldest + length) - window.now).total_seconds()
    return max(1, math.ceil(retry))


def _not_authenticated() -> Unauthenticated:
    return Unauthenticated("not_authenticated", "Log in to continue.")


async def register(session: AsyncSession, data: RegisterIn, ip: str | None) -> None:
    """Register ``data`` without ever revealing whether the email already exists (A2).

    New email -> account created. Existing email (any status) -> nothing changes and
    the submitted password is discarded. Both paths hash the password and return
    None, so status, body and timing are the same.

    Rate limiting (before any hashing): the attempt row is written and COMMITTED
    first, then the window is counted including that row. Every request therefore
    sees all attempts committed before it, so a concurrent burst cannot slip past
    the limit, and a request that fails later (e.g. a DB error after hashing) is
    still counted. The decision depends only on the IP fingerprint, never the email.

    Raises:
        RateLimited: more than REGISTER_PER_IP_LIMIT attempts from this IP in the window.
    """
    settings = get_settings()
    window = timedelta(seconds=settings.REGISTER_WINDOW_SECONDS)
    repo = AuthRepository(session)
    ip_hmac = ip_fingerprint(ip or _UNKNOWN_IP)

    attempt_id = await repo.record_attempt(
        kind="register", email_lower=data.email, ip_hmac=ip_hmac, outcome="failed"
    )
    await session.commit()

    # Counts ALL attempts (any outcome): registration is limited per request, not per failure.
    by_ip = await repo.ip_attempts_since(kind="register", ip_hmac=ip_hmac, window=window)
    # End the read transaction so no connection idles in a transaction during Argon2.
    await session.commit()
    if by_ip.count > settings.REGISTER_PER_IP_LIMIT:
        raise RateLimited(
            "rate_limited",
            "Too many registration attempts. Try again later.",
            retry_after_seconds=_retry_after(by_ip, window),
        )

    # Always hash, even when the email turns out to exist: equal timing.
    password_hash = await passwords.hash_password(data.password)
    created = await repo.insert_user_if_absent(
        name=data.name, email=data.email, password_hash=password_hash
    )
    # The outcome is internal bookkeeping only; it never shapes the response.
    if created:
        await repo.set_attempt_outcome(attempt_id, "succeeded")
    await session.commit()


async def login(session: AsyncSession, data: LoginIn, ip: str | None) -> LoginResult:
    """Check credentials and open a session, never revealing whether the email exists.

    Rate limiting (Task 16a; the Task 15 load test showed the old scheme 429-ing a
    user's own concurrent CORRECT logins, because in-flight attempts were stored as
    failures). Two independent guards, both burst-safe:

    1. Per IP fingerprint (commit-before-check): the attempt is inserted as
       ``pending`` and COMMITTED, then ``pending`` + ``failed`` rows (own included)
       are counted. Any two requests that both pass each counted after committing,
       so the later one saw the other's row: at most LOGIN_FAILED_PER_IP_LIMIT
       attempts per IP can be in flight or failed in the window.
    2. Per email (serialized): a transaction-scoped advisory lock keyed on the
       email string is held from the count through the Argon2 verify to the
       recorded outcome. Under the lock only COMPLETED failures are counted, so
       in-flight correct logins never count, and a wrong-password burst for one
       email reaches Argon2 at most LOGIN_FAILED_PER_EMAIL_LIMIT times.
       Cost: one user's logins run one at a time, each holding a pooled
       connection (and an open transaction) while waiting and during Argon2.
       So guard 2 runs only inside a per-worker login slot
       (LOGIN_MAX_CONCURRENT_PER_WORKER, default DB_POOL_SIZE // 2), acquired
       while the session holds no connection: logins can never take more than
       that share of the pool the redirect uses, whatever the traffic.

    A blocked attempt deletes its own row: it never reached Argon2, so it is not a
    "failed login", and keeping it would push Retry-After out indefinitely. Only
    blocked requests ever delete rows, so this cannot let a burst through. If the
    verify itself raises, the attempt is still recorded as failed. A request
    cancelled mid-verify (client gone) leaves a ``pending`` row: it still counts
    per IP, and no answer was ever sent, so it reveals nothing.

    The decision uses only the email string and IP, never whether the user exists.
    Unknown email -> Argon2 verify against DUMMY_HASH; suspended -> real verify, then
    the same 401. All three failures take the same path and raise the identical error.

    Raises:
        RateLimited: ``rate_limited`` for too many failed logins for this email or
            IP in the window; ``login_busy`` when no worker slot or the per-email
            lock was obtained within LOGIN_LOCK_TIMEOUT_MS (Retry-After = that
            timeout in whole seconds).
        Unauthenticated: wrong password, unknown email, or suspended account.
    """
    settings = get_settings()
    window = timedelta(seconds=settings.LOGIN_WINDOW_SECONDS)
    repo = AuthRepository(session)
    ip_hmac = ip_fingerprint(ip or _UNKNOWN_IP)

    attempt_id = await repo.record_attempt(
        kind="login", email_lower=data.email, ip_hmac=ip_hmac, outcome="pending"
    )
    await session.commit()

    # Guard 1: per IP, in-flight + failed, own row included.
    by_ip = await repo.ip_attempts_since(
        kind="login", ip_hmac=ip_hmac, window=window, outcomes=("pending", "failed")
    )
    if by_ip.count > settings.LOGIN_FAILED_PER_IP_LIMIT:
        await repo.delete_attempt(attempt_id)
        await session.commit()
        raise _login_rate_limited(_retry_after(by_ip, window))
    # End the read transaction: the session holds NO pooled connection while it
    # waits for a worker login slot below.
    await session.commit()

    # Per-worker cap on logins that may hold a pooled connection through the
    # per-email lock wait and Argon2 (16a review): without it, concurrent CORRECT
    # logins (which never count as failures) could occupy the whole pool the
    # redirect shares. Waiting here costs no connection.
    slots = _login_semaphore()
    try:
        await asyncio.wait_for(slots.acquire(), LOGIN_LOCK_TIMEOUT_MS / 1000)
    except TimeoutError:
        await _drop_attempt(session, repo, attempt_id)
        raise _login_busy() from None
    try:
        return await _login_serialized(session, repo, data, attempt_id, window)
    finally:
        slots.release()


async def _login_serialized(
    session: AsyncSession,
    repo: AuthRepository,
    data: LoginIn,
    attempt_id: int,
    window: timedelta,
) -> LoginResult:
    """Guard 2 + verify + outcome, run while holding a worker login slot."""
    settings = get_settings()
    # Guard 2: per email, serialized. The transaction (and lock) stays open until
    # the outcome is committed below.
    try:
        await repo.lock_login_email(data.email, timeout_ms=LOGIN_LOCK_TIMEOUT_MS)
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) != LOCK_NOT_AVAILABLE:
            raise
        await session.rollback()
        await _drop_attempt(session, repo, attempt_id)
        raise _login_busy() from None
    by_email = await repo.email_attempts_since(
        kind="login", email_lower=data.email, window=window, outcomes=("failed",)
    )
    # Own row is pending (not counted), so ">=" here equals the old "own row > limit".
    if by_email.count >= settings.LOGIN_FAILED_PER_EMAIL_LIMIT:
        await _drop_attempt(session, repo, attempt_id)
        raise _login_rate_limited(_retry_after(by_email, window))

    user = await repo.get_user_by_email(data.email)

    # Always exactly one Argon2 verify, whether or not the user exists: equal timing.
    stored_hash = user.password_hash if user is not None else passwords.DUMMY_HASH
    try:
        ok = await passwords.verify_password(data.password, stored_hash)
    except Exception:
        # Still a completed attempt for the limiter; the error itself propagates (500).
        await repo.set_attempt_outcome(attempt_id, "failed")
        await session.commit()
        raise
    if user is None or not ok or user.status == "suspended":
        await repo.set_attempt_outcome(attempt_id, "failed")
        await session.commit()
        raise Unauthenticated("invalid_credentials", LOGIN_FAILED_DETAIL)

    token = new_session_token()
    token_hash = sha256_bytes(token)
    await repo.create_session(
        token_hash=token_hash, user_id=user.id, lifetime=SESSION_LIFETIME
    )
    await repo.set_attempt_outcome(attempt_id, "succeeded")
    await session.commit()
    return LoginResult(token=token, context=_context(user, token_hash))


async def _drop_attempt(session: AsyncSession, repo: AuthRepository, attempt_id: int) -> None:
    """A blocked attempt never reached Argon2: remove its row (see login docstring)."""
    await repo.delete_attempt(attempt_id)
    await session.commit()


def _login_rate_limited(retry_after_seconds: int) -> RateLimited:
    return RateLimited(
        "rate_limited",
        "Too many failed login attempts. Try again later.",
        retry_after_seconds=retry_after_seconds,
    )


def _login_busy() -> RateLimited:
    """Lock wait or worker slot wait timed out. Says nothing about the account or
    failures (email-existence-blind); retry after one full lock timeout."""
    return RateLimited(
        "login_busy",
        "Too many logins are in progress right now. Try again shortly.",
        retry_after_seconds=max(1, math.ceil(LOGIN_LOCK_TIMEOUT_MS / 1000)),
    )


# (event loop, size, semaphore): one per worker process. Rebuilt when the running
# loop or the configured size changes (only happens in tests: one loop per test).
_login_slots: tuple[asyncio.AbstractEventLoop, int, asyncio.Semaphore] | None = None


def _login_slot_count() -> int:
    settings = get_settings()
    if settings.LOGIN_MAX_CONCURRENT_PER_WORKER is not None:
        return settings.LOGIN_MAX_CONCURRENT_PER_WORKER
    return max(1, settings.DB_POOL_SIZE // 2)


def _login_semaphore() -> asyncio.Semaphore:
    global _login_slots
    loop = asyncio.get_running_loop()
    size = _login_slot_count()
    if _login_slots is None or _login_slots[0] is not loop or _login_slots[1] != size:
        _login_slots = (loop, size, asyncio.Semaphore(size))
    return _login_slots[2]


async def resolve_session(session: AsyncSession, token: str | None) -> AuthContext:
    """Validate a raw cookie token and return its session context.

    Expired (30d absolute), idle (7d since last_seen_at) and suspended-user sessions
    are deleted and rejected. last_seen_at is written at most every 5 minutes.

    Raises:
        Unauthenticated: no token, unknown token, or a session no longer valid.
    """
    if not token or len(token) > _MAX_TOKEN_LEN:
        raise _not_authenticated()
    repo = AuthRepository(session)
    token_hash = sha256_bytes(token)
    row = await repo.get_session_with_user(token_hash)
    if row is None:
        raise _not_authenticated()

    idle = row.now - row.last_seen_at
    if (
        row.now >= row.expires_at
        or idle > SESSION_IDLE_LIMIT
        or row.user.status == "suspended"  # defensive: suspension also revokes rows
    ):
        await repo.delete_session(token_hash)
        await session.commit()
        raise _not_authenticated()

    context = _context(row.user, token_hash)
    if idle >= LAST_SEEN_WRITE_INTERVAL:
        await repo.touch_session(token_hash, min_interval=LAST_SEEN_WRITE_INTERVAL)
        await session.commit()
    return context


async def logout(session: AsyncSession, token: str | None) -> None:
    """Revoke the session named by a raw cookie token, if any. Idempotent.

    An absent, unknown, expired or oversized token is simply a no-op.
    """
    if not token or len(token) > _MAX_TOKEN_LEN:
        return
    await AuthRepository(session).delete_session(sha256_bytes(token))
    await session.commit()


def _incorrect(field: str) -> ValidationFailed:
    return ValidationFailed(
        "validation_failed",
        "One or more fields are invalid.",
        errors=[{"field": field, "message": "is incorrect"}],
    )


async def _verify_user_password(
    session: AsyncSession,
    repo: AuthRepository,
    ctx: AuthContext,
    raw: str,
    field: str,
    ip: str | None,
) -> None:
    """Raise a 422 on ``field`` unless ``raw`` matches the user's password.

    Rate limited per user (Task 16a: a stolen session must not allow unlimited Argon2
    guessing of the current password). Commit-before-check, as for registration:
    the check is recorded as failed and COMMITTED, then failed checks in the window
    (own row included) are counted, so a concurrent burst cannot slip past the
    limit. A blocked check deletes its own row (it never reached Argon2); a correct
    password flips its row to succeeded, so successful checks never count (a correct
    password racing concurrent wrong ones can still be blocked, like the old login
    limiter; acceptable for a rare signed-in action). Keyed on the account's email
    (emails never change in v1); only the signed-in user can reach this, so the 429
    tells them nothing about anyone else.

    Raises:
        RateLimited: more than ACCOUNT_PASSWORD_CHECK_PER_USER_LIMIT failed checks.
        ValidationFailed: the password is wrong.
    """
    settings = get_settings()
    window = timedelta(seconds=settings.ACCOUNT_PASSWORD_CHECK_WINDOW_SECONDS)
    key = ctx.user.email.lower()
    attempt_id = await repo.record_attempt(
        kind="password_check",
        email_lower=key,
        ip_hmac=ip_fingerprint(ip or _UNKNOWN_IP),
        outcome="failed",
    )
    await session.commit()

    by_user = await repo.email_attempts_since(
        kind="password_check", email_lower=key, window=window, outcomes=("failed",)
    )
    if by_user.count > settings.ACCOUNT_PASSWORD_CHECK_PER_USER_LIMIT:
        await repo.delete_attempt(attempt_id)
        await session.commit()
        raise RateLimited(
            "rate_limited",
            "Too many incorrect password attempts. Try again later.",
            retry_after_seconds=_retry_after(by_user, window),
        )

    user = await repo.get_user(ctx.user.id)
    # End the read transaction so no connection idles in a transaction during Argon2.
    await session.commit()
    if user is None or not await passwords.verify_password(raw, user.password_hash):
        raise _incorrect(field)
    await repo.set_attempt_outcome(attempt_id, "succeeded")
    # Commit now: the password WAS correct even if the caller's change fails later,
    # and no transaction stays open across the caller's Argon2 hash.
    await session.commit()


async def change_password(
    session: AsyncSession, ctx: AuthContext, data: ChangePasswordIn, ip: str | None = None
) -> None:
    """Change the caller's password; keep this session, revoke all the others.

    Raises:
        RateLimited: too many failed current-password checks for this user.
        ValidationFailed: current password is wrong (field ``current_password``).
    """
    repo = AuthRepository(session)
    await _verify_user_password(
        session, repo, ctx, data.current_password, "current_password", ip
    )
    new_hash = await passwords.hash_password(data.new_password)
    await repo.set_password_hash(ctx.user.id, new_hash)
    await repo.delete_user_sessions(ctx.user.id, except_token_hash=ctx.token_hash)
    await session.commit()


async def request_deletion(
    session: AsyncSession, ctx: AuthContext, data: DeletionRequestIn, ip: str | None = None
) -> None:
    """Schedule the account for purge (30 days) and revoke every session, this one too.

    Raises:
        RateLimited: too many failed password checks for this user.
        ValidationFailed: password is wrong (field ``password``).
    """
    repo = AuthRepository(session)
    await _verify_user_password(session, repo, ctx, data.password, "password", ip)
    await repo.mark_pending_deletion(ctx.user.id)
    await repo.delete_user_sessions(ctx.user.id)
    await session.commit()


async def cancel_deletion(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Restore a pending-deletion account within DELETION_GRACE. No-op for other statuses.

    Raises:
        Forbidden: ``deletion_window_expired`` once the request is 30 days old or more
            (spec 6.4); the account stays pending and the purge job removes it.
    """
    repo = AuthRepository(session)
    if not await repo.clear_pending_deletion(user_id, DELETION_GRACE):
        user = await repo.get_user(user_id)
        if user is not None and user.status == "pending_deletion":
            raise Forbidden(
                "deletion_window_expired",
                "The 30-day window to cancel this account deletion has passed.",
            )
        return
    await session.commit()


# --- operations used by other modules via auth.public ------------------------
# R6: these only execute (no commit); the caller owns the
# transaction (commit/rollback), so they compose atomically with other writes.


async def get_user_by_email(session: AsyncSession, email: str) -> CurrentUser | None:
    user = await AuthRepository(session).get_user_by_email(email)
    return None if user is None else _context(user, b"").user


async def set_status(
    session: AsyncSession, user_id: uuid.UUID, status: Literal["active", "suspended"]
) -> None:
    """Activate or suspend. Suspending also revokes all of the user's sessions."""
    repo = AuthRepository(session)
    await repo.set_status(user_id, status)
    if status == "suspended":
        await repo.delete_user_sessions(user_id)


async def revoke_all_sessions(session: AsyncSession, user_id: uuid.UUID) -> int:
    count = await AuthRepository(session).delete_user_sessions(user_id)
    return count


async def set_password(session: AsyncSession, user_id: uuid.UUID, raw: str) -> None:
    """Set a new password without checking the old one (admin/reset path)."""
    password_hash = await passwords.hash_password(raw)
    await AuthRepository(session).set_password_hash(user_id, password_hash)


async def set_operator(session: AsyncSession, user_id: uuid.UUID, flag: bool) -> None:
    await AuthRepository(session).set_operator(user_id, flag)


async def count_operators(session: AsyncSession) -> int:
    return await AuthRepository(session).count_operators()


async def count_active_operators(session: AsyncSession) -> int:
    """Operators who can act right now (status 'active' AND is_operator)."""
    return await AuthRepository(session).count_active_operators()


async def lock_due_user(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> bool:
    """Row-lock the user if still due for purge (pending >= 30 days); else False.

    The maintenance job calls this at the start of every purge transaction for the
    user, so a deletion cancelled mid-run stops the purge before its next step.
    """
    return await AuthRepository(session).lock_user_pending_since(user_id, now - DELETION_GRACE)


async def users_due_for_purge(session: AsyncSession, now: datetime) -> list[uuid.UUID]:
    """Users pending deletion for at least DELETION_GRACE (30 days)."""
    return await AuthRepository(session).users_pending_since(now - DELETION_GRACE)


async def purge_user(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Hard-delete the user row (sessions cascade). Other modules purge their own data."""
    await AuthRepository(session).delete_user(user_id)


async def delete_expired(session: AsyncSession, now: datetime) -> int:
    """Remove expired/idle sessions and auth attempts older than 24h; returns rows removed."""
    repo = AuthRepository(session)
    removed = await repo.delete_expired_sessions(now, SESSION_IDLE_LIMIT)
    removed += await repo.delete_attempts_before(now - ATTEMPT_RETENTION)
    return removed
