"""SQLAlchemy models for the analytics tables. Private to the analytics module.

The schema is owned by alembic/versions/0004_analytics.py (spec section 7).
There is deliberately no IP, user-agent or full-referrer column (spec 9.4).
"""

import uuid
from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Click(Base):
    __tablename__ = "clicks"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    link_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("links.id", ondelete="CASCADE"))
    destination_version: Mapped[int] = mapped_column(Integer)
    clicked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    country: Mapped[str | None] = mapped_column(Text)
    device_type: Mapped[str] = mapped_column(Text)
    browser: Mapped[str] = mapped_column(Text)
    os: Mapped[str] = mapped_column(Text)
    referrer_host: Mapped[str | None] = mapped_column(Text)
    is_bot: Mapped[bool] = mapped_column(Boolean)


class ClickDaily(Base):
    """Per-link UTC-day totals; filled by the maintenance job (spec 6.5)."""

    __tablename__ = "click_daily"

    link_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("links.id", ondelete="CASCADE"), primary_key=True
    )
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    clicks: Mapped[int] = mapped_column(BigInteger)
    bot_clicks: Mapped[int] = mapped_column(BigInteger)
