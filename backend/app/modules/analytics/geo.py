"""IP -> country lookup against a local DB-IP "IP to Country Lite" .mmdb (spec 5.4).

The lookup is local, so the IP never leaves the server. IP geolocation by DB-IP
(https://db-ip.com), licensed CC BY 4.0. Nothing here logs an IP.
"""

import logging
from typing import Protocol

import maxminddb

logger = logging.getLogger(__name__)


class CountryLookup(Protocol):
    def country(self, ip: str) -> str | None:
        """ISO 3166-1 alpha-2 code (upper case) or None when unknown/invalid."""
        ...


class NullCountryLookup:
    """Used when no database is available: every country is unknown."""

    def country(self, ip: str) -> str | None:
        return None

    def close(self) -> None:
        return None


class MaxMindCountryLookup:
    """Opens the .mmdb once (memory-mapped); reads are thread-safe and CPU-light."""

    def __init__(self, path: str) -> None:
        self._reader = maxminddb.open_database(path)

    def country(self, ip: str) -> str | None:
        try:
            record = self._reader.get(ip)
        except (ValueError, TypeError):  # not an IP address
            return None
        if not isinstance(record, dict):
            return None
        country = record.get("country")
        code = country.get("iso_code") if isinstance(country, dict) else None
        return code.upper() if isinstance(code, str) else None

    def close(self) -> None:
        self._reader.close()


def load_country_lookup(path: str) -> CountryLookup:
    """Open the database, or fall back to NullCountryLookup with ONE warning.

    Called once per process at startup. Clicks are still recorded without it.
    """
    try:
        return MaxMindCountryLookup(path)
    except (OSError, maxminddb.InvalidDatabaseError, ValueError) as e:
        logger.warning(
            "geoip_db_unavailable",
            extra={"path": path, "error_type": type(e).__name__},
        )
        return NullCountryLookup()
