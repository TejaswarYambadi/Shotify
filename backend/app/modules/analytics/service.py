"""Click recording (spec 6.1 step 4). Runs as a BackgroundTask after the redirect response.

Privacy (spec 9.4): the IP exists only as a local value handed to the country
lookup; the raw user agent and referrer are reduced before anything is stored.
Failure logs carry the link id, request id (via the log filter) and exception
CLASS only: exception messages can embed the IP (e.g. ipaddress/maxminddb
ValueErrors), so neither str(exc) nor tracebacks are logged here.
"""

import logging
import re
from typing import TYPE_CHECKING

from app.core import db
from app.modules.analytics import repository
from app.modules.analytics.enrichment import parse_user_agent, referrer_host
from app.modules.analytics.geo import CountryLookup, NullCountryLookup, load_country_lookup

if TYPE_CHECKING:  # runtime import would be circular (public imports service)
    from app.modules.analytics.public import ClickInput

logger = logging.getLogger(__name__)

_COUNTRY_RE = re.compile(r"[A-Z]{2}")  # mirrors CHECK (country ~ '^[A-Z]{2}$')

# Module-level holder: set once per process by the app lifespan (load_lookup).
_lookup: CountryLookup = NullCountryLookup()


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
        logger.error(
            "click_record_failed",
            extra={"link_id": str(data.link_id), "error_type": type(e).__name__},
        )
