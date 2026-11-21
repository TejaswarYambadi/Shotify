"""Data access for analytics tables. Flush/execute only; callers own the transaction."""

import uuid
from datetime import datetime

from sqlalchemy import insert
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
