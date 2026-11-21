"""Response shapes for the analytics reporting endpoints (spec 8.1)."""

import uuid
from datetime import date

from pydantic import BaseModel


class DailyPoint(BaseModel):
    day: date  # UTC day
    clicks: int


class BreakdownItem(BaseModel):
    value: str | None  # None = unknown country / direct referrer
    clicks: int


class VersionItem(BaseModel):
    version: int
    clicks: int


class AnalyticsOut(BaseModel):
    total: int
    daily: list[DailyPoint]
    countries: list[BreakdownItem]
    devices: list[BreakdownItem]
    browsers: list[BreakdownItem]
    os: list[BreakdownItem]
    referrers: list[BreakdownItem]
    versions: list[VersionItem]


class LinkSummary(BaseModel):
    link_id: uuid.UUID
    clicks_30d: int


class LinkSummariesOut(BaseModel):
    items: list[LinkSummary]
