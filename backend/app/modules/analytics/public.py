"""analytics public contract: the ONLY analytics module others may import (spec 5.3)."""

import uuid
from dataclasses import dataclass
from datetime import datetime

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


__all__ = ["ClickInput", "record_click", "shutdown", "startup"]
