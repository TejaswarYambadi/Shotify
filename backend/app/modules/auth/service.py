"""Auth business rules. No FastAPI here; SQL lives in the repository."""

import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import RateLimited, Unauthenticated
from app.core.security import ip_fingerprint, new_session_token, sha256_bytes
from app.modules.auth import passwords
from app.modules.auth.models import User
from app.modules.auth.repository import AttemptWindow, AuthRepository
from app.modules.auth.schemas import LoginIn, RegisterIn

# Spec 9.1 session rules (fixed by the spec, so constants rather than settings).
SESSION_COOKIE = "lf_session"
SESSION_LIFETIME = timedelta(days=30)  # absolute, from login
SESSION_IDLE_LIMIT = timedelta(days=7)  # measured from last_seen_at
LAST_SEEN_WRITE_INTERVAL = timedelta(minutes=5)
# A1 / 6.4: pending-deletion accounts are purged 30 days after the request.
DELETION_GRACE = timedelta(days=30)
# Longer than any real token (token_urlsafe(32) is 43 chars); bounds hashing input.
_MAX_TOKEN_LEN = 256

LOGIN_FAILED_DETAIL = "Invalid email or password"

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
        kind="register", email_lower=data.email, ip_hmac=ip_hmac, succeeded=False
    )
    await session.commit()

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
    # `succeeded` is internal bookkeeping only; it never shapes the response.
    if created:
        await repo.mark_attempt_succeeded(attempt_id)
    await session.commit()


async def login(session: AsyncSession, data: LoginIn, ip: str | None) -> LoginResult:
    """Check credentials and open a session, never revealing whether the email exists.

    Rate limiting comes first and is burst-safe: the attempt is recorded as FAILED
    and committed, then failed attempts (own row included) are counted per email and
    per IP fingerprint. Only a successful login flips its row to succeeded, so a
    crash later in the request still counts as a failure. A blocked attempt removes
    its own row again: blocked requests never reach Argon2, so they are not "failed
    logins", and keeping them would push Retry-After out indefinitely. This cannot
    let a burst through: any two requests that both pass each counted after
    committing, so the later counter saw the other's row, and rows are only ever
    removed by requests that were themselves blocked.

    The decision uses only the email string and IP, never whether the user exists.
    Unknown email -> Argon2 verify against DUMMY_HASH; suspended -> real verify, then
    the same 401. All three failures raise the identical error.

    Raises:
        RateLimited: too many failed logins for this email or IP in the window.
        Unauthenticated: wrong password, unknown email, or suspended account.
    """
    settings = get_settings()
    window = timedelta(seconds=settings.LOGIN_WINDOW_SECONDS)
    repo = AuthRepository(session)
    ip_hmac = ip_fingerprint(ip or _UNKNOWN_IP)

    attempt_id = await repo.record_attempt(
        kind="login", email_lower=data.email, ip_hmac=ip_hmac, succeeded=False
    )
    await session.commit()

    by_email = await repo.email_attempts_since(
        kind="login", email_lower=data.email, window=window, failed_only=True
    )
    by_ip = await repo.ip_attempts_since(
        kind="login", ip_hmac=ip_hmac, window=window, failed_only=True
    )
    blocked = [
        w
        for w, limit in (
            (by_email, settings.LOGIN_FAILED_PER_EMAIL_LIMIT),
            (by_ip, settings.LOGIN_FAILED_PER_IP_LIMIT),
        )
        if w.count > limit
    ]
    if blocked:
        await repo.delete_attempt(attempt_id)
        await session.commit()
        raise RateLimited(
            "rate_limited",
            "Too many failed login attempts. Try again later.",
            retry_after_seconds=max(_retry_after(w, window) for w in blocked),
        )

    user = await repo.get_user_by_email(data.email)
    # End the read transaction so no connection idles in a transaction during Argon2.
    await session.commit()

    # Always exactly one Argon2 verify, whether or not the user exists: equal timing.
    stored_hash = user.password_hash if user is not None else passwords.DUMMY_HASH
    ok = await passwords.verify_password(data.password, stored_hash)
    if user is None or not ok or user.status == "suspended":
        raise Unauthenticated("invalid_credentials", LOGIN_FAILED_DETAIL)

    token = new_session_token()
    token_hash = sha256_bytes(token)
    await repo.create_session(
        token_hash=token_hash, user_id=user.id, lifetime=SESSION_LIFETIME
    )
    await repo.mark_attempt_succeeded(attempt_id)
    await session.commit()
    return LoginResult(token=token, context=_context(user, token_hash))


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


async def logout(session: AsyncSession, token_hash: bytes) -> None:
    """Revoke exactly the current session."""
    await AuthRepository(session).delete_session(token_hash)
    await session.commit()
