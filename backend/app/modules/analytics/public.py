"""analytics public contract: the ONLY analytics module others may import (spec 5.3)."""

import uuid
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class ClickInput:
    link_id: uuid.UUID
    version: int
    ip: str | None
    user_agent: str | None
    referer: str | None
    clicked_at: datetime


async def record_click(data: ClickInput) -> None:
    """Record one click. Stub until Task 10 provides the real implementation."""


__all__ = ["ClickInput", "record_click"]
