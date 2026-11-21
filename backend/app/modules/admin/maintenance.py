"""Hourly maintenance job (spec 6.4, 6.5, 9.4, 11): purges, rollups and retention.

``run(now, engine)`` takes a session-level ``pg_try_advisory_lock`` on a dedicated
connection held for the whole run, so two runs never overlap; a second run returns
``skipped=True`` at once. Steps, in this order:

1. purge links deleted more than 30 days ago (clicks in batches, then ONE transaction
   retires the code and deletes the link)
2. purge accounts pending deletion for 30+ days (each link as in 1, then the user)
3. roll completed UTC days into click_daily, THEN expire raw clicks older than 365 days
4. delete expired sessions and auth attempts older than 24 hours
5. delete admin audit rows older than 730 days

This job owns every transaction (R6: the public functions it calls only execute).
Deletes run in batches of BATCH_SIZE rows, each batch its own transaction. Every
step is idempotent, so a crashed run is simply finished by the next one.

Failure isolation: one failing link, user or step is logged (``maintenance_item_failed``)
and counted in ``failures``; the rest of the run continues, so one poisoned row cannot
stop privacy retention for everyone. Maintenance is not audited (spec 11); it logs one
JSON summary line with counts only (no IDs, emails, codes or URLs).
"""

import dataclasses
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.modules.admin import repository
from app.modules.analytics import public as analytics
from app.modules.auth import public as auth
from app.modules.links import public as links

logger = logging.getLogger(__name__)

BATCH_SIZE = 5000  # rows per transaction (spec 11)
AUDIT_RETENTION = timedelta(days=730)  # spec 9.4: admin audit log kept 2 years

_TRY_LOCK = text("SELECT pg_try_advisory_lock(hashtext('linkforge_maintenance'))")
_UNLOCK = text("SELECT pg_advisory_unlock(hashtext('linkforge_maintenance'))")

Sessions = async_sessionmaker[AsyncSession]


@dataclass(slots=True)
class MaintenanceReport:
    skipped: bool = False
    links_purged: int = 0
    users_purged: int = 0
    clicks_deleted_for_purge: int = 0
    days_rolled: int = 0
    clicks_expired: int = 0
    sessions_and_attempts_deleted: int = 0
    audit_rows_deleted: int = 0
    failures: int = 0

    def as_dict(self) -> dict[str, int | bool]:
        return dataclasses.asdict(self)

    def summary(self) -> str:
        return " ".join(f"{k}={v}" for k, v in self.as_dict().items())


class _UserNoLongerDue(Exception):
    """The account's deletion was cancelled (or the user is gone) mid-purge."""


async def run(now: datetime, engine: AsyncEngine) -> MaintenanceReport:
    """Run all steps under the maintenance advisory lock; skipped if another run holds it."""
    async with engine.connect() as lock_conn:
        got = (await lock_conn.execute(_TRY_LOCK)).scalar_one()
        await lock_conn.commit()  # end the implicit transaction; the session lock persists
        if not got:
            report = MaintenanceReport(skipped=True)
            _log_summary(report, 0.0)
            return report
        try:
            return await run_steps(async_sessionmaker(engine, expire_on_commit=False), now)
        finally:
            await _release(lock_conn)


async def _release(lock_conn) -> None:
    try:
        await lock_conn.execute(_UNLOCK)
        await lock_conn.commit()
    except Exception:
        # Never hand a connection that may still hold the lock back to the pool:
        # invalidating closes it, and closing a session releases its advisory locks.
        logger.warning("maintenance_unlock_failed", exc_info=True)
        await lock_conn.invalidate()


async def run_steps(sessions: Sessions, now: datetime) -> MaintenanceReport:
    """The five steps in order, without the lock (tests drive this directly)."""
    started = time.perf_counter()
    report = MaintenanceReport()
    await _isolated(report, "purge_links", lambda: _purge_due_links(sessions, now, report))
    await _isolated(report, "purge_users", lambda: _purge_due_users(sessions, now, report))
    await _isolated(report, "rollup_expire", lambda: _rollup_and_expire(sessions, now, report))
    await _isolated(report, "auth_expiry", lambda: _expire_auth(sessions, now, report))
    await _isolated(report, "audit_expiry", lambda: _expire_audit(sessions, now, report))
    _log_summary(report, time.perf_counter() - started)
    return report


# ---- helpers -------------------------------------------------------------------------


async def _isolated(
    report: MaintenanceReport, step: str, work: Callable[[], Awaitable[None]]
) -> None:
    """Run one unit of work; on error log it, count it and let the run continue."""
    try:
        await work()
    except Exception as exc:
        report.failures += 1
        # Type + SQLSTATE only, no exc_info: driver messages can carry Postgres DETAIL
        # text with row IDs. The SQLSTATE is a fixed 5-char code and safe to log.
        extra = {"step": step, "error_type": type(exc).__name__}
        sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None)
        if isinstance(sqlstate, str) and len(sqlstate) == 5:
            extra["sqlstate"] = sqlstate
        logger.error("maintenance_item_failed", extra=extra)


async def _drain(sessions: Sessions, batch: Callable[[AsyncSession], Awaitable[int]]) -> int:
    """Repeat a bounded delete, one transaction per batch, until a batch comes up short."""
    total = 0
    while True:
        async with sessions() as s:
            n = await batch(s)
            await s.commit()
        total += n
        if n < BATCH_SIZE:
            return total


def _log_summary(report: MaintenanceReport, seconds: float) -> None:
    logger.info(
        "maintenance_run",
        extra={"maintenance": report.as_dict(), "duration_ms": round(seconds * 1000)},
    )


# ---- steps 1 + 2: purges (spec 6.4) ---------------------------------------------------


async def _purge_one_link(
    sessions: Sessions,
    link_id: uuid.UUID,
    now: datetime,
    report: MaintenanceReport,
    owner_due: uuid.UUID | None = None,
) -> None:
    """Clicks in batches first, then one transaction retires the code and deletes the link.

    ``owner_due``: account purge; the owner is re-checked and row-locked in every
    transaction (raises _UserNoLongerDue if the deletion was cancelled). Otherwise the
    link itself must still be due when the final transaction locks it.
    """

    async def guard(s: AsyncSession) -> None:
        if owner_due is not None and not await auth.lock_due_user(s, owner_due, now):
            raise _UserNoLongerDue

    async def click_batch(s: AsyncSession) -> int:
        await guard(s)
        return await analytics.delete_clicks_for_link(s, link_id, BATCH_SIZE)

    report.clicks_deleted_for_purge += await _drain(sessions, click_batch)

    async with sessions() as s:
        await guard(s)
        purged = await links.purge_link(s, link_id, now, only_if_due=owner_due is None)
        await s.commit()
    if purged:
        report.links_purged += 1


async def _purge_due_links(sessions: Sessions, now: datetime, report: MaintenanceReport) -> None:
    async with sessions() as s:
        due = await links.links_due_for_purge(s, now)
    for link_id in due:
        await _isolated(
            report, "purge_link", lambda lid=link_id: _purge_one_link(sessions, lid, now, report)
        )


async def _purge_user(
    sessions: Sessions, user_id: uuid.UUID, now: datetime, report: MaintenanceReport
) -> None:
    try:
        async with sessions() as s:
            link_ids = await links.link_ids_of_user(s, user_id)
        for link_id in link_ids:
            await _purge_one_link(sessions, link_id, now, report, owner_due=user_id)

        async with sessions() as s:
            if not await auth.lock_due_user(s, user_id, now):
                raise _UserNoLongerDue
            # The user row is locked: no link can be added for this user now. Deleting
            # the user with links left would cascade them WITHOUT retiring their codes.
            if await links.link_ids_of_user(s, user_id):
                raise RuntimeError("user still owns links; retrying next run")
            await auth.purge_user(s, user_id)
            await s.commit()
        report.users_purged += 1
    except _UserNoLongerDue:
        logger.info("maintenance_user_purge_cancelled")


async def _purge_due_users(sessions: Sessions, now: datetime, report: MaintenanceReport) -> None:
    async with sessions() as s:
        due = await auth.users_due_for_purge(s, now)
    for user_id in due:
        await _isolated(
            report, "purge_user", lambda uid=user_id: _purge_user(sessions, uid, now, report)
        )


# ---- step 3: rollup, then raw-click expiry (spec 6.5) -----------------------------------


async def _rollup_and_expire(sessions: Sessions, now: datetime, report: MaintenanceReport) -> None:
    # The rollup commits BEFORE any raw click is deleted; if it fails, this raises and
    # nothing is expired, so a day's total can never be lost.
    async with sessions() as s:
        report.days_rolled += await analytics.rollup_completed_days(s, now)
        await s.commit()

    async def batch(s: AsyncSession) -> int:
        return await analytics.expire_clicks_batch(s, now, BATCH_SIZE)

    report.clicks_expired += await _drain(sessions, batch)


# ---- steps 4 + 5: auth and audit retention (spec 9.4) ------------------------------------


async def _expire_auth(sessions: Sessions, now: datetime, report: MaintenanceReport) -> None:
    async with sessions() as s:
        report.sessions_and_attempts_deleted += await auth.delete_expired(s, now)
        await s.commit()


async def _expire_audit(sessions: Sessions, now: datetime, report: MaintenanceReport) -> None:
    cutoff = now - AUDIT_RETENTION

    async def batch(s: AsyncSession) -> int:
        return await repository.delete_audit_before_batch(s, cutoff, BATCH_SIZE)

    report.audit_rows_deleted += await _drain(sessions, batch)
