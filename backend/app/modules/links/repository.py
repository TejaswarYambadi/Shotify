"""Links data access. Execute + flush only; the service owns commits (R6)."""

import uuid
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import func, or_, select, text, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.links.models import Link, LinkDestination, ShortCode


def _escape_like(term: str) -> str:
    """Make % _ and backslash literal inside an ILIKE pattern."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def lock_user_link_creation(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Serialize this user's creates until commit (transaction-scoped advisory lock)."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"link_create:{user_id}"},
    )


async def recent_create_stats(
    session: AsyncSession, owner_id: uuid.UUID, window: timedelta
) -> tuple[int, datetime | None]:
    """(count, oldest created_at) of the owner's links created within the window."""
    row = (
        await session.execute(
            select(func.count(), func.min(Link.created_at)).where(
                Link.owner_id == owner_id,
                Link.created_at > func.now() - window,
            )
        )
    ).one()
    return row[0], row[1]


async def claim_code(session: AsyncSession, code: str) -> bool:
    """Reserve ``code`` in short_codes; False if it was ever issued (active or retired).

    ON CONFLICT DO NOTHING waits for a concurrent in-flight insert of the same
    code, then reports the conflict without raising, so the transaction stays usable.
    """
    result = await session.execute(
        pg_insert(ShortCode)
        .values(code=code)
        .on_conflict_do_nothing(index_elements=[ShortCode.code])
        .returning(ShortCode.code)
    )
    return result.scalar_one_or_none() is not None


async def code_exists(session: AsyncSession, code: str) -> bool:
    return (
        await session.execute(select(ShortCode.code).where(ShortCode.code == code))
    ).scalar_one_or_none() is not None


async def insert_link(
    session: AsyncSession,
    *,
    owner_id: uuid.UUID,
    code: str,
    is_custom_alias: bool,
    title: str | None,
    destination_url: str,
) -> Link:
    """Insert the link and its destination version 1 (changed_by = owner)."""
    link = Link(
        owner_id=owner_id,
        code=code,
        is_custom_alias=is_custom_alias,
        title=title,
        destination_url=destination_url,
    )
    session.add(link)
    await session.flush()
    session.add(
        LinkDestination(
            link_id=link.id, version=1, url=destination_url, changed_by=owner_id
        )
    )
    await session.flush()
    await session.refresh(link)  # load server defaults (created_at, version)
    return link


async def get_owned(
    session: AsyncSession, owner_id: uuid.UUID, link_id: uuid.UUID
) -> Link | None:
    return (
        await session.execute(
            select(Link).where(Link.id == link_id, Link.owner_id == owner_id)
        )
    ).scalar_one_or_none()


async def owned_ids(
    session: AsyncSession, owner_id: uuid.UUID, ids: list[uuid.UUID]
) -> set[uuid.UUID]:
    if not ids:
        return set()
    rows = await session.execute(
        select(Link.id).where(Link.owner_id == owner_id, Link.id.in_(ids))
    )
    return set(rows.scalars())


async def list_links(
    session: AsyncSession,
    owner_id: uuid.UUID,
    *,
    status: Literal["active", "deleted"],
    q: str | None,
    limit: int,
    after: tuple[datetime, uuid.UUID] | None,
) -> list[Link]:
    """Newest first (created_at DESC, id DESC); uses links_owner_created_idx.

    Returns up to ``limit`` + 1 rows so the caller can tell if another page exists.
    """
    stmt = select(Link).where(Link.owner_id == owner_id)
    stmt = stmt.where(
        Link.deleted_at.is_not(None) if status == "deleted" else Link.deleted_at.is_(None)
    )
    if q:
        pattern = f"%{_escape_like(q)}%"
        stmt = stmt.where(
            or_(
                *(
                    col.ilike(pattern, escape="\\")
                    for col in (Link.code, Link.title, Link.destination_url)
                )
            )
        )
    if after:
        stmt = stmt.where(tuple_(Link.created_at, Link.id) < tuple_(*after))
    stmt = stmt.order_by(Link.created_at.desc(), Link.id.desc()).limit(limit + 1)
    return list((await session.execute(stmt)).scalars())
