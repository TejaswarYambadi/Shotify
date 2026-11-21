"""analytics public contract: the ONLY analytics module others may import (spec 5.3)."""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics import service


@dataclass(frozen=True, slots=True)
class ClickInput:
    """Request metadata for one click. Lives in memory only; ip is never persisted."""

    link_id: uuid.UUID
    version: int
    ip: str | None
    user_agent: str | None
    referer: str | None
    clicked_at: datetime

    def __repr__(self) -> str:  # keep ip/UA/referer out of any accidental log or traceback
        return f"ClickInput(link_id={self.link_id}, version={self.version})"


async def record_click(data: ClickInput) -> None:
    """Record one click (BackgroundTask after a redirect).

    Documented R6 exception: opens and commits its OWN session, because the
    request session is already closed. Catches every exception and logs
    ``click_record_failed`` (link id + request id, never the IP). Never raises.
    """
    await service.record_click(data)


def startup(geoip_db_path: str) -> None:
    """App lifespan: load the country lookup once per process."""
    service.load_lookup(geoip_db_path)


def shutdown() -> None:
    service.close_lookup()



# ---- retention primitives for the admin maintenance job (spec 6.4 / 6.5) ----------
# R6: each call executes ONE bounded statement and never commits. The caller (the
# maintenance job) commits after every call, so each batch is its own transaction,
# and loops until a call returns fewer than ``batch`` rows.

DEFAULT_BATCH = 5000


async def delete_clicks_for_link(
    session: AsyncSession, link_id: uuid.UUID, batch: int = DEFAULT_BATCH
) -> int:
    """Delete up to ``batch`` raw clicks of one link (before purging it); returns the count.

    Raises:
        ValueError: ``batch`` < 1.
    """
    return await service.delete_clicks_for_link(session, link_id, batch)


async def rollup_completed_days(session: AsyncSession, now: datetime) -> int:
    """Upsert click_daily for completed UTC days; returns rows written. Idempotent.

    Must run (and commit) before ``expire_clicks_batch`` so no total is ever lost.
    """
    return await service.rollup_completed_days(session, now)


async def expire_clicks_batch(
    session: AsyncSession, now: datetime, batch: int = DEFAULT_BATCH
) -> int:
    """Delete up to ``batch`` raw clicks older than 365 days (day-aligned, UTC).

    Raises:
        ValueError: ``batch`` < 1.
    """
    return await service.expire_clicks_batch(session, now, batch)


__all__ = [
    "DEFAULT_BATCH",
    "ClickInput",
    "delete_clicks_for_link",
    "expire_clicks_batch",
    "record_click",
    "rollup_completed_days",
    "shutdown",
    "startup",
]
