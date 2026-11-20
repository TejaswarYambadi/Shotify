"""Auth business rules. No FastAPI or SQL here."""

import math
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import RateLimited
from app.core.security import ip_fingerprint
from app.modules.auth import passwords
from app.modules.auth.repository import AuthRepository
from app.modules.auth.schemas import RegisterIn

# Spec 8.3: registrations per IP fingerprint.
REGISTER_LIMIT = 10
REGISTER_WINDOW = timedelta(hours=1)

# Used when the client address is unknown, so such requests still share a bucket.
_UNKNOWN_IP = "unknown"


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
        RateLimited: more than REGISTER_LIMIT attempts from this IP in the window.
    """
    repo = AuthRepository(session)
    ip_hmac = ip_fingerprint(ip or _UNKNOWN_IP)

    attempt_id = await repo.record_attempt(
        kind="register", email_lower=data.email, ip_hmac=ip_hmac, succeeded=False
    )
    await session.commit()

    count, oldest, now = await repo.ip_attempts_since(
        kind="register", ip_hmac=ip_hmac, window=REGISTER_WINDOW
    )
    # End the read transaction so no connection idles in a transaction during Argon2.
    await session.commit()
    if count > REGISTER_LIMIT:
        retry = REGISTER_WINDOW.total_seconds()
        if oldest is not None:
            retry = ((oldest + REGISTER_WINDOW) - now).total_seconds()
        raise RateLimited(
            "rate_limited",
            "Too many registration attempts. Try again later.",
            retry_after_seconds=max(1, math.ceil(retry)),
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
