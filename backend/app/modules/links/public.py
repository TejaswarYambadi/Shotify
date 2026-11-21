"""links public contract: the ONLY links module others may import (spec 5.3).

Functions here take the AsyncSession first, and never commit (R6): writers flush only.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound
from app.modules.auth.public import CurrentUser, require_user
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
    status: Literal["active", "deleted", "disabled"]  # disabled wins when both are set
    destination_url: str
    destination_version: int
    is_disabled: bool = False
    is_deleted: bool = False  # both flags, so "disabled" never hides an owner delete


async def history(
    session: AsyncSession, link_id: uuid.UUID
) -> list[DestinationVersion]:
    """Destination versions of any link, newest first (no ownership check)."""
    rows = await repository.history_rows(session, link_id)
    return [DestinationVersion(*r) for r in rows]


async def set_disabled(
    session: AsyncSession, link_id: uuid.UUID, disabled: bool
) -> bool:
    """Set or clear disabled_at; idempotent (re-disabling keeps the first timestamp).

    Returns False when ``link_id`` matches no link. Flushes only; the caller commits (R6).
    """
    return await repository.set_disabled_at(session, link_id, disabled)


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
        is_disabled=link.disabled_at is not None,
        is_deleted=link.deleted_at is not None,
    )


@dataclass(frozen=True, slots=True)
class Target:
    """An active link: where to redirect and which destination version served."""

    link_id: uuid.UUID
    url: str
    version: int


@dataclass(frozen=True, slots=True)
class Unavailable:
    """The code was issued but cannot redirect. The reason is deliberately not exposed."""


@dataclass(frozen=True, slots=True)
class NotFoundCode:
    """The code was never issued."""


UNAVAILABLE = Unavailable()
NOT_FOUND_CODE = NotFoundCode()


async def resolve_code(
    session: AsyncSession, code: str
) -> Target | Unavailable | NotFoundCode:
    """Resolve a (normalised) short code with a single query. Read-only; no commit.

    Unavailable covers: code without a link, retired code, deleted or disabled
    link, and an owner who is not active. Callers must not distinguish them.
    """
    row = await repository.resolve_code_row(session, code)
    if row is None:
        return NOT_FOUND_CODE
    if (
        row.link_id is None
        or row.retired_at is not None
        or row.deleted_at is not None
        or row.disabled_at is not None
        or row.is_active is not True
    ):
        return UNAVAILABLE
    return Target(row.link_id, row.destination_url, row.destination_version)


# ---- purge (spec 6.4), driven by the admin maintenance job. Never commit (R6).

# A soft-deleted link is restorable while deleted_at >= now - 30 days (service
# RESTORE_WINDOW); it becomes due for purge only once strictly older than that.
PURGE_AFTER = timedelta(days=30)


async def links_due_for_purge(session: AsyncSession, now: datetime) -> list[uuid.UUID]:
    """Links soft-deleted more than 30 days before ``now`` (no longer restorable)."""
    return await repository.ids_deleted_before(session, now - PURGE_AFTER)


async def link_ids_of_user(session: AsyncSession, user_id: uuid.UUID) -> list[uuid.UUID]:
    """Every link the user owns, deleted or not (account purge)."""
    return await repository.ids_of_owner(session, user_id)


async def purge_link(
    session: AsyncSession, link_id: uuid.UUID, now: datetime, *, only_if_due: bool = False
) -> bool:
    """Retire the link's code, then hard-delete the link, in the caller's transaction.

    The link row is locked first; ``short_codes.retired_at`` is set BEFORE the link
    row disappears, and the short_codes row itself is never deleted, so the code can
    never be issued again. Cascades remove link_destinations, clicks and click_daily;
    callers delete clicks in batches beforehand to keep this transaction small.

    With ``only_if_due`` the link must still be deleted more than 30 days before
    ``now`` (guards against a restore between selection and purge).
    Returns False (and changes nothing) when the link is gone or no longer due.
    """
    code = await repository.lock_for_purge(
        session, link_id, now - PURGE_AFTER if only_if_due else None
    )
    if code is None:
        return False
    await repository.retire_code(session, code, now)
    await repository.delete_link_row(session, link_id)
    await session.flush()
    return True


__all__ = [
    "NOT_FOUND_CODE",
    "PURGE_AFTER",
    "UNAVAILABLE",
    "CurrentUser",
    "DestinationVersion",
    "LinkAdminView",
    "LinkRef",
    "NotFoundCode",
    "Target",
    "Unavailable",
    "get_link_by_code",
    "get_owned_link",
    "history",
    "link_ids_of_user",
    "links_due_for_purge",
    "owned_link_ids",
    "purge_link",
    "require_user",
    "resolve_code",
    "set_disabled",
]
