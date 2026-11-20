"""All SQL for the auth module's own tables."""

from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import AuthAttempt, User


class AuthRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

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

    async def ip_attempts_since(
        self, *, kind: str, ip_hmac: bytes, window: timedelta
    ) -> tuple[int, datetime | None, datetime]:
        """(count, oldest attempted_at, db now) for this IP fingerprint in the window.

        Uses auth_attempts_ip_idx (kind, ip_hmac, attempted_at).
        """
        now = func.now()
        stmt = select(func.count(), func.min(AuthAttempt.attempted_at), now).where(
            AuthAttempt.kind == kind,
            AuthAttempt.ip_hmac == ip_hmac,
            AuthAttempt.attempted_at > now - window,
        )
        count, oldest, db_now = (await self.session.execute(stmt)).one()
        return count, oldest, db_now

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
