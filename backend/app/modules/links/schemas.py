"""Request and response models for the links API."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

LinkStatus = Literal["active", "deleted", "disabled"]
AliasReason = Literal["taken", "reserved", "invalid_format"]


class CreateLinkIn(BaseModel):
    # Destination and alias are validated in the service (they have their own
    # error codes and field-level messages), so only shape is checked here.
    destination_url: str
    alias: str | None = Field(default=None, max_length=64)
    title: str | None = Field(default=None, max_length=200)

    @field_validator("title")
    @classmethod
    def _blank_title_is_none(cls, v: str | None) -> str | None:
        v = v.strip() if v else v
        return v or None

    @field_validator("alias")
    @classmethod
    def _blank_alias_is_none(cls, v: str | None) -> str | None:
        return v or None


class LinkOut(BaseModel):
    id: uuid.UUID
    code: str
    short_url: str
    is_custom_alias: bool
    title: str | None
    destination_url: str
    destination_version: int
    status: LinkStatus
    deleted_at: datetime | None
    created_at: datetime
    updated_at: datetime


class LinkPage(BaseModel):
    items: list[LinkOut]
    next_cursor: str | None


class AliasAvailabilityOut(BaseModel):
    available: bool
    reason: AliasReason | None
