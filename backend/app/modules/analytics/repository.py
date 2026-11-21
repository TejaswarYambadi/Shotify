"""Data access for analytics tables. Flush/execute only; callers own the transaction."""

import uuid
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.models import Click


async def insert_click(
    session: AsyncSession,
    *,
    link_id: uuid.UUID,
    destination_version: int,
    clicked_at: datetime,
    country: str | None,
    device_type: str,
    browser: str,
    os: str,
    referrer_host: str | None,
    is_bot: bool,
) -> None:
    """One INSERT, no RETURNING (nothing reads the id on the hot path)."""
    await session.execute(
        insert(Click).values(
            link_id=link_id,
            destination_version=destination_version,
            clicked_at=clicked_at,
            country=country,
            device_type=device_type,
            browser=browser,
            os=os,
            referrer_host=referrer_host,
            is_bot=is_bot,
        )
    )


# ---- reporting (read-only). Every query filters link_id + a half-open clicked_at
# range first, so it uses clicks_link_time_idx (link_id, clicked_at). Days are UTC.

_BOT = "AND NOT is_bot"  # static fragment; the only SQL varied by a flag


async def daily_counts(
    session: AsyncSession,
    link_id: uuid.UUID,
    start: date,
    end: date,
    *,
    include_bots: bool,
) -> list[tuple[date, int]]:
    """One row per UTC day in [start, end], zero-filled in SQL (generate_series + LEFT JOIN)."""
    days = (end - start).days + 1
    lo, hi = _bounds(start, end)
    rows = await session.execute(
        text(
            f"""
            SELECT d.day, COALESCE(c.n, 0) AS clicks
            FROM (SELECT CAST(:start AS date) + g AS day
                  FROM generate_series(0, :days - 1) AS g) AS d
            LEFT JOIN (
                SELECT (clicked_at AT TIME ZONE 'UTC')::date AS day, count(*) AS n
                FROM clicks
                WHERE link_id = :link_id AND clicked_at >= :lo AND clicked_at < :hi
                {"" if include_bots else _BOT}
                GROUP BY 1
            ) AS c ON c.day = d.day
            ORDER BY d.day
            """
        ),
        {"start": start, "days": days, "link_id": link_id, "lo": lo, "hi": hi},
    )
    return [(r.day, int(r.clicks)) for r in rows]


async def breakdowns(
    session: AsyncSession,
    link_id: uuid.UUID,
    start: date,
    end: date,
    *,
    include_bots: bool,
    top: int = 10,
) -> list[tuple[str, str | None, int]]:
    """(dimension, value, clicks) for the top-N of each dimension plus all versions.

    A single scan via GROUPING SETS; ranking happens on the (small) grouped rows.
    Ties break by value ascending, NULL last, so results are deterministic.
    """
    lo, hi = _bounds(start, end)
    rows = await session.execute(
        text(
            f"""
            SELECT dim, value, n FROM (
                SELECT dim, value, n,
                       row_number() OVER (
                           PARTITION BY dim ORDER BY n DESC, value ASC NULLS LAST
                       ) AS rn
                FROM (
                    SELECT CASE
                        WHEN GROUPING(country) = 0 THEN 'countries'
                        WHEN GROUPING(device_type) = 0 THEN 'devices'
                        WHEN GROUPING(browser) = 0 THEN 'browsers'
                        WHEN GROUPING(os) = 0 THEN 'os'
                        WHEN GROUPING(referrer_host) = 0 THEN 'referrers'
                        ELSE 'versions' END AS dim,
                    COALESCE(country, device_type, browser, os, referrer_host,
                             destination_version::text) AS value,
                    count(*) AS n
                    FROM clicks
                    WHERE link_id = :link_id AND clicked_at >= :lo AND clicked_at < :hi
                    {"" if include_bots else _BOT}
                    GROUP BY GROUPING SETS (
                        (country), (device_type), (browser), (os),
                        (referrer_host), (destination_version)
                    )
                ) AS g
            ) AS ranked
            WHERE dim = 'versions' OR rn <= :top
            """
        ),
        {"link_id": link_id, "lo": lo, "hi": hi, "top": top},
    )
    return [(r.dim, r.value, int(r.n)) for r in rows]


async def clicks_by_link(
    session: AsyncSession, link_ids: list[uuid.UUID], start: date, end: date
) -> dict[uuid.UUID, int]:
    """Non-bot clicks per link in [start, end] UTC days; links without clicks are absent."""
    if not link_ids:
        return {}
    lo, hi = _bounds(start, end)
    rows = await session.execute(
        select(Click.link_id, func.count())
        .where(
            Click.link_id.in_(link_ids),
            Click.clicked_at >= lo,
            Click.clicked_at < hi,
            Click.is_bot.is_(False),
        )
        .group_by(Click.link_id)
    )
    return {link_id: int(n) for link_id, n in rows}


def _bounds(start: date, end: date) -> tuple[datetime, datetime]:
    """Half-open [start 00:00Z, end+1 00:00Z) so whole UTC days are covered."""
    lo = datetime.combine(start, time.min, tzinfo=timezone.utc)
    hi = datetime.combine(end + timedelta(days=1), time.min, tzinfo=timezone.utc)
    return lo, hi
