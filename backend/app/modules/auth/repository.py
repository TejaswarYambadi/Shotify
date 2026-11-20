"""All SQL for the auth module's own tables."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import AuthAttempt, Session, User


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
        self, *, kind: str, ip_hmac: bytes, window: timedelta, failed_only: bool = False
    ) -> AttemptWindow:
        """Attempts from this IP fingerprint in the window (auth_attempts_ip_idx)."""
        return await self._window(
            AuthAttempt.ip_hmac == ip_hmac, kind=kind, window=window, failed_only=failed_only
        )

    async def email_attempts_since(
        self, *, kind: str, email_lower: str, window: timedelta, failed_only: bool = False
    ) -> AttemptWindow:
        """Attempts for this email in the window (auth_attempts_email_idx)."""
        return await self._window(
            AuthAttempt.email_lower == email_lower,
            kind=kind,
            window=window,
            failed_only=failed_only,
        )

    async def _window(
        self, key_filter, *, kind: str, window: timedelta, failed_only: bool
    ) -> AttemptWindow:
        now = func.now()
        stmt = select(func.count(), func.min(AuthAttempt.attempted_at), now).where(
            AuthAttempt.kind == kind,
            key_filter,
            AuthAttempt.attempted_at > now - window,
        )
        if failed_only:
            stmt = stmt.where(AuthAttempt.succeeded.is_(False))
        count, oldest, db_now = (await self.session.execute(stmt)).one()
        return AttemptWindow(count=count, oldest=oldest, now=db_now)

    async def record_attempt(
        self, *, kind: str, email_lower: str, ip_hmac: bytes, succeeded: bool
    ) -> int:
        """Insert one attempt row and return its id (not committed here)."""
        attempt = AuthAttempt(
            kind=kind, email_lower=email_lower, ip_hmac=ip_hmac, succeeded=succeeded
        )
        self.session.add(attempt)
        await self.session.flush()
        return attempt.id

    async def mark_attempt_succeeded(self, attempt_id: int) -> None:
        await self.session.execute(
            update(AuthAttempt)
            .where(AuthAttempt.id == attempt_id)
            .values(succeeded=True)
        )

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
