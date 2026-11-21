"""Click recording (spec 6.1 step 4). Runs as a BackgroundTask after the redirect response.

Privacy (spec 9.4): the IP exists only as a local value handed to the country
lookup; the raw user agent and referrer are reduced before anything is stored.
Failure logs carry the link id, request id (via the log filter) and exception
CLASS only: exception messages can embed the IP (e.g. ipaddress/maxminddb
ValueErrors), so neither str(exc) nor tracebacks are logged here.
"""

import logging
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import db
from app.modules.analytics import repository
from app.modules.analytics.enrichment import parse_user_agent, referrer_host
from app.modules.analytics.geo import CountryLookup, NullCountryLookup, load_country_lookup
from app.modules.analytics.schemas import (
    AnalyticsOut,
    BreakdownItem,
    DailyPoint,
    LinkSummariesOut,
    LinkSummary,
    VersionItem,
)
from app.modules.links import public as links

if TYPE_CHECKING:  # runtime import would be circular (public imports service)
    from app.modules.analytics.public import ClickInput

logger = logging.getLogger(__name__)

_COUNTRY_RE = re.compile(r"[A-Z]{2}")  # mirrors CHECK (country ~ '^[A-Z]{2}$')

# Module-level holder: set once per process by the app lifespan (load_lookup).
_lookup: CountryLookup = NullCountryLookup()

# Clicks lost since this worker process started (each click_record_failed line
# carries the running total). Per process: with N uvicorn workers, sum the latest
# value logged by each worker. Only touched on the event loop, so no lock needed.
_dropped_clicks = 0


def get_country_lookup() -> CountryLookup:
    return _lookup


def set_country_lookup(lookup: CountryLookup) -> None:
    global _lookup
    _lookup = lookup


def load_lookup(path: str) -> None:
    """Startup: open the GeoIP database once (falls back to NullCountryLookup)."""
    set_country_lookup(load_country_lookup(path))


def close_lookup() -> None:
    """Shutdown: release the memory map and reset to the null lookup."""
    close = getattr(_lookup, "close", None)
    if callable(close):
        close()
    set_country_lookup(NullCountryLookup())


def _country(ip: str | None) -> str | None:
    if not ip:
        return None
    code = (_lookup.country(ip) or "").upper()
    return code if _COUNTRY_RE.fullmatch(code) else None


async def record_click(data: "ClickInput") -> None:
    """Enrich and insert one click in its OWN short transaction. Never raises."""
    try:
        ua = parse_user_agent(data.user_agent)
        country = _country(data.ip)
        # One short transaction: a single INSERT, then commit (R6 exception).
        async with db.SessionMaker() as session, session.begin():
            await repository.insert_click(
                session,
                link_id=data.link_id,
                destination_version=data.version,
                clicked_at=data.clicked_at,
                country=country,
                device_type=ua.device_type,
                browser=ua.browser,
                os=ua.os,
                referrer_host=referrer_host(data.referer),
                is_bot=ua.is_bot,
            )
    except Exception as e:  # analytics must never break redirects (spec 6.1)
        global _dropped_clicks
        _dropped_clicks += 1
        extra = {
            "link_id": str(data.link_id),
            "error_type": type(e).__name__,
            "dropped_clicks_total": _dropped_clicks,
        }
        # SQLSTATE (e.g. 23503) is a fixed 5-char code: safe, unlike the driver message.
        sqlstate = getattr(getattr(e, "orig", None), "sqlstate", None)
        if isinstance(sqlstate, str) and len(sqlstate) == 5:
            extra["sqlstate"] = sqlstate
        logger.error("click_record_failed", extra=extra)


# ---- reporting (spec 8.1, 17) ---------------------------------------------------
# Source is raw ``clicks`` only: the longest range (12m = 365 days) equals the raw
# retention window, and click_daily only holds totals rolled up AFTER retention.

RANGE_DAYS = {"7d": 7, "30d": 30, "90d": 90, "12m": 365}
SUMMARY_DAYS = 30
MAX_SUMMARY_IDS = 100


def _today() -> date:
    """Current UTC date; the single clock read of the reports (tests pin it)."""
    return datetime.now(timezone.utc).date()


def _window(days: int) -> tuple[date, date]:
    """The last ``days`` UTC days ending today, inclusive."""
    end = _today()
    return end - timedelta(days=days - 1), end


async def link_report(
    session: AsyncSession,
    owner_id: uuid.UUID,
    link_id: uuid.UUID,
    range_: str,
    *,
    include_bots: bool,
) -> AnalyticsOut:
    """Per-link report. Deleted links stay readable (spec 17).

    Raises:
        NotFound: unknown link or someone else's (never 403).
    """
    await links.get_owned_link(session, owner_id, link_id)
    start, end = _window(RANGE_DAYS[range_])
    daily = await repository.daily_counts(session, link_id, start, end, include_bots=include_bots)
    rows = await repository.breakdowns(session, link_id, start, end, include_bots=include_bots)

    by_dim: dict[str, list[BreakdownItem]] = {
        k: [] for k in ("countries", "devices", "browsers", "os", "referrers")
    }
    versions: list[VersionItem] = []
    for dim, value, n in rows:
        if dim == "versions":
            versions.append(VersionItem(version=int(value or 0), clicks=n))
        else:
            by_dim[dim].append(BreakdownItem(value=value, clicks=n))
    for items in by_dim.values():  # deterministic: clicks desc, value asc, NULL last
        items.sort(key=lambda i: (-i.clicks, i.value is None, i.value or ""))
    versions.sort(key=lambda v: v.version)

    return AnalyticsOut(
        total=sum(n for _, n in daily),
        daily=[DailyPoint(day=d, clicks=n) for d, n in daily],
        versions=versions,
        **by_dim,
    )


async def link_summaries(
    session: AsyncSession, owner_id: uuid.UUID, ids: list[uuid.UUID]
) -> LinkSummariesOut:
    """30-day non-bot click counts for the caller's own links; others are omitted."""
    unique = list(dict.fromkeys(ids))  # drop duplicates, keep request order
    owned = await links.owned_link_ids(session, owner_id, unique)
    wanted = [i for i in unique if i in owned]
    start, end = _window(SUMMARY_DAYS)
    counts = await repository.clicks_by_link(session, wanted, start, end)
    return LinkSummariesOut(
        items=[LinkSummary(link_id=i, clicks_30d=counts.get(i, 0)) for i in wanted]
    )


# ---- retention (spec 6.4 / 6.5), driven by the admin maintenance job --------------
# Execute only (R6): the maintenance job owns every transaction and batch commit.

RAW_RETENTION = timedelta(days=365)
# Recently rolled days are recomputed each run, so clicks recorded a moment after
# midnight (background task) still land in yesterday's total.
RECOMPUTE_DAYS = 1
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=timezone.utc)


def retention_cutoff(now: datetime) -> datetime:
    """Midnight UTC 365 days before today: raw clicks before it expire.

    Day-aligned on purpose: a UTC day is either fully kept or fully expired, so a
    retained day's raw rows are always complete when it is (re)rolled up.
    """
    return _midnight(now.astimezone(timezone.utc).date() - RAW_RETENTION)


def _check_batch(batch: int) -> None:
    if batch < 1:
        raise ValueError(f"'batch' must be >= 1, got {batch}")


async def delete_clicks_for_link(session: AsyncSession, link_id: uuid.UUID, batch: int) -> int:
    _check_batch(batch)
    return await repository.delete_clicks_batch(session, link_id, batch)


async def rollup_completed_days(session: AsyncSession, now: datetime) -> int:
    """Roll completed UTC days (< today) into click_daily; returns rows written.

    1. Days older than the retention cutoff (about to expire) that have no total yet
       are filled; an existing total there is final and is never overwritten.
    2. Retained days from the last rolled day (minus RECOMPUTE_DAYS) up to yesterday
       are recomputed from raw rows: ON CONFLICT DO UPDATE, idempotent.
    Today is never rolled up (incomplete).
    """
    today = now.astimezone(timezone.utc).date()
    cutoff = retention_cutoff(now)
    cutoff_day = cutoff.date()
    rolled = await repository.rollup_fill_missing(session, _EPOCH, cutoff)
    latest = await repository.latest_rolled_day(session)
    start_day = cutoff_day if latest is None else max(
        cutoff_day, latest - timedelta(days=RECOMPUTE_DAYS)
    )
    if start_day < today:
        rolled += await repository.rollup_recompute(
            session, _midnight(start_day), _midnight(today), cutoff_day
        )
    return rolled


async def expire_clicks_batch(session: AsyncSession, now: datetime, batch: int) -> int:
    """Delete up to ``batch`` raw clicks older than the retention cutoff."""
    _check_batch(batch)
    return await repository.delete_clicks_before_batch(session, retention_cutoff(now), batch)
