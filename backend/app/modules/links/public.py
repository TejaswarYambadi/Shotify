"""links public contract: the ONLY links module others may import (spec 5.3).

Functions here take the AsyncSession first, only read, and never commit (R6).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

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


__all__ = ["LinkRef", "get_owned_link", "owned_link_ids"]
