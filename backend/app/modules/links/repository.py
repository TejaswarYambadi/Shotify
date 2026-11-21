"""Links data access. Execute + flush only; the service owns commits (R6)."""

import uuid
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import Row, func, or_, select, text, tuple_, update
from sqlalchemy import delete as sql_delete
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


async def lock_user_link_edits(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Serialize this user's destination edits until commit (advisory lock)."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"link_edit:{user_id}"},
    )


async def get_owned_for_update(
    session: AsyncSession, owner_id: uuid.UUID, link_id: uuid.UUID
) -> Link | None:
    """Owner's link row locked FOR UPDATE; populate_existing refreshes stale state."""
    return (
        await session.execute(
            select(Link)
            .where(Link.id == link_id, Link.owner_id == owner_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def recent_edit_stats(
    session: AsyncSession, user_id: uuid.UUID, window: timedelta
) -> tuple[int, datetime | None]:
    """(count, oldest created_at) of the user's edits (version > 1) in the window."""
    row = (
        await session.execute(
            select(func.count(), func.min(LinkDestination.created_at)).where(
                LinkDestination.changed_by == user_id,
                LinkDestination.version > 1,
                LinkDestination.created_at > func.now() - window,
            )
        )
    ).one()
    return row[0], row[1]


async def add_destination_version(
    session: AsyncSession, link: Link, *, url: str, changed_by: uuid.UUID
) -> None:
    """Append version n+1, point the link at it. Caller holds the row lock."""
    version = link.destination_version + 1
    session.add(
        LinkDestination(link_id=link.id, version=version, url=url, changed_by=changed_by)
    )
    link.destination_url = url
    link.destination_version = version
    await session.flush()


async def touch(session: AsyncSession, link: Link) -> None:
    """Bump updated_at and flush pending attribute changes; reload server values."""
    link.updated_at = func.now()
    await session.flush()
    await session.refresh(link)


async def history_rows(
    session: AsyncSession, link_id: uuid.UUID
) -> list[tuple[int, str, str | None, uuid.UUID, datetime]]:
    """(version, url, previous_url, changed_by, created_at), newest first."""
    prev = func.lag(LinkDestination.url).over(order_by=LinkDestination.version)
    rows = await session.execute(
        select(
            LinkDestination.version,
            LinkDestination.url,
            prev.label("previous_url"),
            LinkDestination.changed_by,
            LinkDestination.created_at,
        )
        .where(LinkDestination.link_id == link_id)
        .order_by(LinkDestination.version.desc())
    )
    return [tuple(r) for r in rows]


async def mark_deleted(session: AsyncSession, link: Link) -> None:
    """Soft-delete; an already-deleted link keeps its first deleted_at."""
    if link.deleted_at is None:
        link.deleted_at = func.now()
        await touch(session, link)


async def clear_deleted(session: AsyncSession, link: Link) -> None:
    link.deleted_at = None
    await touch(session, link)


async def get_by_code(session: AsyncSession, code: str) -> Link | None:
    return (
        await session.execute(select(Link).where(Link.code == code))
    ).scalar_one_or_none()


async def set_disabled_at(
    session: AsyncSession, link_id: uuid.UUID, disabled: bool
) -> bool:
    """Set/clear disabled_at; False when the id matches no link.

    Disabling keeps the first timestamp (coalesce), so repeating it is idempotent.
    """
    result = await session.execute(
        update(Link)
        .where(Link.id == link_id)
        .values(
            disabled_at=func.coalesce(Link.disabled_at, func.now()) if disabled else None
        )
    )
    await session.flush()
    return result.rowcount > 0


async def resolve_code_row(session: AsyncSession, code: str) -> Row | None:
    """One statement for the redirect hot path.

    short_codes LEFT JOIN links LEFT JOIN auth_user_status (the published view
    from the auth module; the users table is never read here, spec 5.3 rule 2).
    Both outer joins keep a bare/retired code visible so the caller can answer
    410 rather than 404.
    """
    return (
        await session.execute(
            text(
                "SELECT sc.retired_at, l.id AS link_id, l.destination_url, "
                "l.destination_version, l.deleted_at, l.disabled_at, aus.is_active "
                "FROM short_codes sc "
                "LEFT JOIN links l ON l.code = sc.code "
                "LEFT JOIN auth_user_status aus ON aus.user_id = l.owner_id "
                "WHERE sc.code = :code"
            ),
            {"code": code},
        )
    ).one_or_none()


# ---- purge (maintenance job, spec 6.4). Execute only; the caller owns the transaction.


async def ids_deleted_before(session: AsyncSession, cutoff: datetime) -> list[uuid.UUID]:
    """Links soft-deleted strictly before ``cutoff`` (uses links_deleted_at_idx)."""
    rows = await session.execute(
        select(Link.id).where(Link.deleted_at < cutoff).order_by(Link.deleted_at, Link.id)
    )
    return list(rows.scalars())


async def ids_of_owner(session: AsyncSession, owner_id: uuid.UUID) -> list[uuid.UUID]:
    rows = await session.execute(
        select(Link.id).where(Link.owner_id == owner_id).order_by(Link.id)
    )
    return list(rows.scalars())


async def lock_for_purge(
    session: AsyncSession, link_id: uuid.UUID, deleted_before: datetime | None
) -> str | None:
    """Row-lock the link (FOR UPDATE) and return its code, or None if it is gone or,
    with ``deleted_before``, no longer due (e.g. restored since it was selected)."""
    stmt = select(Link.code).where(Link.id == link_id).with_for_update()
    if deleted_before is not None:
        stmt = stmt.where(Link.deleted_at < deleted_before)
    return (await session.execute(stmt)).scalar_one_or_none()


async def retire_code(session: AsyncSession, code: str, now: datetime) -> None:
    """Mark the code retired; an earlier retirement time is kept."""
    await session.execute(
        update(ShortCode)
        .where(ShortCode.code == code)
        .values(retired_at=func.coalesce(ShortCode.retired_at, now))
    )


async def delete_link_row(session: AsyncSession, link_id: uuid.UUID) -> None:
    """Hard delete; link_destinations, clicks and click_daily go by ON DELETE CASCADE.
    The short_codes row stays (no cascade on that FK), so the code is never reissued."""
    await session.execute(sql_delete(Link).where(Link.id == link_id))
