"""links public contract: the ONLY links module others may import (spec 5.3).

Functions here take the AsyncSession first, and never commit (R6): writers flush only.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound
from app.modules.links import repository


@dataclass(frozen=True, slots=True)
class LinkRef:
    id: uuid.UUID
    code: str
    deleted_at: datetime | None
    disabled_at: datetime | None


async def get_owned_link(
    session: AsyncSession, owner_id: uuid.UUID, link_id: uuid.UUID
) -> LinkRef:
    """Return the owner's link (deleted or not).

    Raises:
        NotFound: no such link, or it belongs to someone else (never 403).
    """
    link = await repository.get_owned(session, owner_id, link_id)
    if link is None:
        raise NotFound("link_not_found", "Link not found.")
    return LinkRef(link.id, link.code, link.deleted_at, link.disabled_at)


async def owned_link_ids(
    session: AsyncSession, owner_id: uuid.UUID, ids: list[uuid.UUID]
) -> set[uuid.UUID]:
    """The subset of ``ids`` that belong to ``owner_id``."""
    return await repository.owned_ids(session, owner_id, ids)




@dataclass(frozen=True, slots=True)
class DestinationVersion:
    version: int
    url: str
    previous_url: str | None
    changed_by: uuid.UUID
    created_at: datetime


@dataclass(frozen=True, slots=True)
class LinkAdminView:
    id: uuid.UUID
    code: str
    owner_id: uuid.UUID
    status: Literal["active", "deleted", "disabled"]
    destination_url: str
    destination_version: int


async def history(
    session: AsyncSession, link_id: uuid.UUID
) -> list[DestinationVersion]:
    """Destination versions of any link, newest first (no ownership check)."""
    rows = await repository.history_rows(session, link_id)
    return [DestinationVersion(*r) for r in rows]


async def set_disabled(
    session: AsyncSession, link_id: uuid.UUID, disabled: bool
) -> None:
    """Set or clear disabled_at. Flushes only; the caller commits (R6)."""
    await repository.set_disabled_at(session, link_id, disabled)


async def get_link_by_code(session: AsyncSession, code: str) -> LinkAdminView | None:
    link = await repository.get_by_code(session, code)
    if link is None:
        return None
    status: Literal["active", "deleted", "disabled"] = (
        "disabled" if link.disabled_at else "deleted" if link.deleted_at else "active"
    )
    return LinkAdminView(
        link.id,
        link.code,
        link.owner_id,
        status,
        link.destination_url,
        link.destination_version,
    )


__all__ = [
    "DestinationVersion",
    "LinkAdminView",
    "LinkRef",
    "get_link_by_code",
    "get_owned_link",
    "history",
    "owned_link_ids",
    "set_disabled",
]
