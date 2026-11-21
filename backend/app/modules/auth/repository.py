"""All SQL for the auth module's own tables."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.modules.auth.models import AuthAttempt, Session, User

Outcome = Literal["pending", "failed", "succeeded"]

# SQLSTATE lock_not_available: raised when lock_timeout expires while waiting.
LOCK_NOT_AVAILABLE = "55P03"


async def lock_login_email(
    conn: AsyncSession | AsyncConnection, email_lower: str, *, timeout_ms: int
) -> None:
    """Take the per-email login lock for the rest of the current transaction.

    Serializes check -> Argon2 verify -> record for one email string (existence-
    blind: unknown emails lock the same way). Waits at most ``timeout_ms``; past
    that Postgres raises lock_not_available (SQLSTATE 55P03). set_config(.., true)
    is transaction-local, like the lock itself.
    """
    await conn.execute(
        text("SELECT set_config('lock_timeout', :t, true)"), {"t": f"{int(timeout_ms)}ms"}
    )
    await conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"login:{email_lower}"},
    )


@dataclass(frozen=True, slots=True)
class AttemptWindow:
    """Attempts counted in a window: count, oldest attempted_at, and DB now()."""

    count: int
    oldest: datetime | None
    now: datetime


@dataclass(frozen=True, slots=True)
class SessionRow:
    """A session joined with its user, plus the DB's now() for expiry checks."""

    user: User
    last_seen_at: datetime
    expires_at: datetime
    now: datetime


class AuthRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # --- users ---------------------------------------------------------------

    async def insert_user_if_absent(self, *, name: str, email: str, password_hash: str) -> bool:
        """Insert a user unless the email (case-insensitive) exists. True if inserted.

        ON CONFLICT on the users_email_lower_uq expression index: a duplicate, or
        the loser of a concurrent race for the same new email, is a silent no-op.
        """
        stmt = (
            insert(User)
            .values(name=name, email=email, password_hash=password_hash)
            .on_conflict_do_nothing(index_elements=[func.lower(User.email)])
            .returning(User.id)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def get_user_by_email(self, email: str) -> User | None:
        """Case-insensitive lookup using the users_email_lower_uq expression."""
        stmt = select(User).where(func.lower(User.email) == func.lower(email))
        return (await self.session.execute(stmt)).scalar_one_or_none()

    # --- auth_attempts -------------------------------------------------------

    async def ip_attempts_since(
        self,
        *,
        kind: str,
        ip_hmac: bytes,
        window: timedelta,
        outcomes: tuple[Outcome, ...] | None = None,
    ) -> AttemptWindow:
        """Attempts from this IP fingerprint in the window (auth_attempts_ip_idx).

        ``outcomes`` restricts the count (None = every attempt).
        """
        return await self._window(
            AuthAttempt.ip_hmac == ip_hmac, kind=kind, window=window, outcomes=outcomes
        )

    async def email_attempts_since(
        self,
        *,
        kind: str,
        email_lower: str,
        window: timedelta,
        outcomes: tuple[Outcome, ...] | None = None,
    ) -> AttemptWindow:
        """Attempts for this email in the window (auth_attempts_email_idx)."""
        return await self._window(
            AuthAttempt.email_lower == email_lower,
            kind=kind,
            window=window,
            outcomes=outcomes,
        )

    async def _window(
        self, key_filter, *, kind: str, window: timedelta, outcomes: tuple[Outcome, ...] | None
    ) -> AttemptWindow:
        now = func.now()
        stmt = select(func.count(), func.min(AuthAttempt.attempted_at), now).where(
            AuthAttempt.kind == kind,
            key_filter,
            AuthAttempt.attempted_at > now - window,
        )
        if outcomes is not None:
            stmt = stmt.where(AuthAttempt.outcome.in_(outcomes))
        count, oldest, db_now = (await self.session.execute(stmt)).one()
        return AttemptWindow(count=count, oldest=oldest, now=db_now)

    async def record_attempt(
        self, *, kind: str, email_lower: str, ip_hmac: bytes, outcome: Outcome
    ) -> int:
        """Insert one attempt row and return its id (not committed here)."""
        attempt = AuthAttempt(
            kind=kind, email_lower=email_lower, ip_hmac=ip_hmac, outcome=outcome
        )
        self.session.add(attempt)
        await self.session.flush()
        return attempt.id

    async def set_attempt_outcome(self, attempt_id: int, outcome: Outcome) -> None:
        await self.session.execute(
            update(AuthAttempt).where(AuthAttempt.id == attempt_id).values(outcome=outcome)
        )

    async def lock_login_email(self, email_lower: str, *, timeout_ms: int) -> None:
        """See module-level ``lock_login_email``."""
        await lock_login_email(self.session, email_lower, timeout_ms=timeout_ms)

    async def delete_attempt(self, attempt_id: int) -> None:
        await self.session.execute(delete(AuthAttempt).where(AuthAttempt.id == attempt_id))

    # --- sessions ------------------------------------------------------------

    async def create_session(
        self, *, token_hash: bytes, user_id: uuid.UUID, lifetime: timedelta
    ) -> None:
        """Insert a session expiring ``lifetime`` after the DB's now() (absolute)."""
        await self.session.execute(
            insert(Session).values(
                token_hash=token_hash,
                user_id=user_id,
                expires_at=func.now() + lifetime,
            )
        )

    async def get_session_with_user(self, token_hash: bytes) -> SessionRow | None:
        stmt = (
            select(User, Session.last_seen_at, Session.expires_at, func.now())
            .join(Session, Session.user_id == User.id)
            .where(Session.token_hash == token_hash)
        )
        row = (await self.session.execute(stmt)).one_or_none()
        if row is None:
            return None
        user, last_seen_at, expires_at, now = row
        return SessionRow(user=user, last_seen_at=last_seen_at, expires_at=expires_at, now=now)

    async def touch_session(self, token_hash: bytes, *, min_interval: timedelta) -> None:
        """Set last_seen_at = now() unless it was already written within min_interval."""
        await self.session.execute(
            update(Session)
            .where(
                Session.token_hash == token_hash,
                Session.last_seen_at <= func.now() - min_interval,
            )
            .values(last_seen_at=func.now())
        )

    async def delete_session(self, token_hash: bytes) -> None:
        await self.session.execute(delete(Session).where(Session.token_hash == token_hash))

    async def delete_user_sessions(
        self, user_id: uuid.UUID, *, except_token_hash: bytes | None = None
    ) -> int:
        stmt = delete(Session).where(Session.user_id == user_id)
        if except_token_hash is not None:
            stmt = stmt.where(Session.token_hash != except_token_hash)
        return (await self.session.execute(stmt)).rowcount

    async def delete_expired_sessions(self, now: datetime, idle_limit: timedelta) -> int:
        """Sessions past absolute expiry or idle beyond the limit."""
        stmt = delete(Session).where(
            (Session.expires_at <= now) | (Session.last_seen_at < now - idle_limit)
        )
        return (await self.session.execute(stmt)).rowcount

    async def delete_attempts_before(self, cutoff: datetime) -> int:
        stmt = delete(AuthAttempt).where(AuthAttempt.attempted_at < cutoff)
        return (await self.session.execute(stmt)).rowcount

    # --- account lifecycle / admin helpers ----------------------------------

    async def get_user(self, user_id: uuid.UUID) -> User | None:
        return (
            await self.session.execute(select(User).where(User.id == user_id))
        ).scalar_one_or_none()

    async def set_password_hash(self, user_id: uuid.UUID, password_hash: str) -> None:
        await self.session.execute(
            update(User)
            .where(User.id == user_id)
            .values(password_hash=password_hash, updated_at=func.now())
        )

    async def mark_pending_deletion(self, user_id: uuid.UUID) -> bool:
        """active -> pending_deletion with deletion_requested_at=now() (CHECK needs both)."""
        result = await self.session.execute(
            update(User)
            .where(User.id == user_id, User.status == "active")
            .values(
                status="pending_deletion",
                deletion_requested_at=func.now(),
                updated_at=func.now(),
            )
            .returning(User.id)
        )
        return result.scalar_one_or_none() is not None

    async def clear_pending_deletion(self, user_id: uuid.UUID, grace: timedelta) -> bool:
        """pending_deletion -> active, only while the request is younger than ``grace``.

        False when not pending or the window has expired. The UPDATE row-locks the user,
        so it serializes with the purge job's FOR UPDATE (lock_user_pending_since): it
        waits, then re-evaluates the WHERE against the committed row (or finds it gone).
        """
        result = await self.session.execute(
            update(User)
            .where(
                User.id == user_id,
                User.status == "pending_deletion",
                # same boundary as users_pending_since: exactly `grace` ago is expired
                User.deletion_requested_at > func.now() - grace,
            )
            .values(status="active", deletion_requested_at=None, updated_at=func.now())
            .returning(User.id)
        )
        return result.scalar_one_or_none() is not None

    async def set_status(self, user_id: uuid.UUID, status: str) -> None:
        """Set active/suspended; always clears deletion_requested_at (CHECK invariant)."""
        await self.session.execute(
            update(User)
            .where(User.id == user_id)
            .values(status=status, deletion_requested_at=None, updated_at=func.now())
        )

    async def set_operator(self, user_id: uuid.UUID, flag: bool) -> None:
        await self.session.execute(
            update(User)
            .where(User.id == user_id)
            .values(is_operator=flag, updated_at=func.now())
        )

    async def count_operators(self) -> int:
        stmt = select(func.count()).select_from(User).where(User.is_operator.is_(True))
        return (await self.session.execute(stmt)).scalar_one()

    async def count_active_operators(self) -> int:
        stmt = (
            select(func.count())
            .select_from(User)
            .where(User.is_operator.is_(True), User.status == "active")
        )
        return (await self.session.execute(stmt)).scalar_one()

    async def lock_user_pending_since(self, user_id: uuid.UUID, cutoff: datetime) -> bool:
        """FOR UPDATE the user row if still pending deletion since ``cutoff``.

        Holding this lock blocks a concurrent cancel (UPDATE) and new links (their FK
        check takes FOR KEY SHARE on this row) until the caller's transaction ends.
        """
        stmt = (
            select(User.id)
            .where(
                User.id == user_id,
                User.status == "pending_deletion",
                User.deletion_requested_at <= cutoff,
            )
            .with_for_update()
        )
        return (await self.session.execute(stmt)).scalar_one_or_none() is not None

    async def users_pending_since(self, cutoff: datetime) -> list[uuid.UUID]:
        stmt = select(User.id).where(
            User.status == "pending_deletion", User.deletion_requested_at <= cutoff
        )
        return list((await self.session.execute(stmt)).scalars())

    async def delete_user(self, user_id: uuid.UUID) -> None:
        """Delete the user row; sessions go with it (ON DELETE CASCADE)."""
        await self.session.execute(delete(User).where(User.id == user_id))
