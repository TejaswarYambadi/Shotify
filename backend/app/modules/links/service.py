"""Links use cases. HTTP-facing functions here commit their own transaction."""

import base64
import binascii
import math
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import (
    Conflict,
    Forbidden,
    NotFound,
    RateLimited,
    ValidationFailed,
)
from app.modules.auth.public import CurrentUser
from app.modules.links import repository
from app.modules.links.codes import generate_code
from app.modules.links.models import Link
from app.modules.links.schemas import (
    AliasAvailabilityOut,
    CreateLinkIn,
    DestinationVersionOut,
    HistoryOut,
    LinkOut,
    LinkPage,
    UpdateLinkIn,
)
from app.modules.links.validation import normalize_alias, validate_destination

MAX_CODE_ATTEMPTS = 5
RESTORE_WINDOW = timedelta(days=30)  # spec 6.4: soft-deleted links restorable for 30 days

# Alias-availability counters, per worker process: (user_id, window bucket) -> hits.
# LIMITATION (accepted for v1): each uvicorn worker counts separately, so the
# effective cap is up to UVICORN_WORKERS x the configured limit. Stale buckets
# are dropped on every call, so the dict holds only the current window's users.
_alias_hits: dict[tuple[uuid.UUID, int], int] = {}


def _retry_after(oldest: datetime | None, window: timedelta) -> int:
    """Seconds until the oldest counted event leaves the window (at least 1)."""
    if oldest is None:
        return 1
    remaining = (oldest + window - datetime.now(oldest.tzinfo)).total_seconds()
    return max(1, math.ceil(remaining))


def _not_found() -> NotFound:
    return NotFound("link_not_found", "Link not found.")


def _parse_id(raw_id: str) -> uuid.UUID:
    """Malformed ids are a 404 (same as unknown), never a 422."""
    try:
        return uuid.UUID(raw_id)
    except ValueError:
        raise _not_found() from None


def link_out(link: Link) -> LinkOut:
    """Map a row to the API shape.

    short_url uses https only when COOKIE_SECURE is on (i.e. served behind TLS),
    otherwise http, so local dev links are clickable.
    """
    s = get_settings()
    scheme = "https" if s.COOKIE_SECURE else "http"
    status: Literal["active", "deleted", "disabled"] = (
        "disabled" if link.disabled_at else "deleted" if link.deleted_at else "active"
    )
    return LinkOut(
        id=link.id,
        code=link.code,
        short_url=f"{scheme}://{s.PUBLIC_HOST}/{link.code}",
        is_custom_alias=link.is_custom_alias,
        title=link.title,
        destination_url=link.destination_url,
        destination_version=link.destination_version,
        status=status,
        deleted_at=link.deleted_at,
        created_at=link.created_at,
        updated_at=link.updated_at,
    )


async def create_link(
    session: AsyncSession, user: CurrentUser, data: CreateLinkIn
) -> LinkOut:
    """Create a link with its short code and destination version 1, atomically.

    Raises:
        ValidationFailed: bad destination or alias.
        RateLimited: LINK_CREATE_PER_USER_LIMIT reached in the window.
        Conflict: alias already issued (active or retired): alias_taken.
        RuntimeError: MAX_CODE_ATTEMPTS generated codes all collided (becomes a
            logged 500; with ~78e9 codes this signals a broken generator).
    """
    settings = get_settings()
    destination = validate_destination(data.destination_url, settings.PUBLIC_HOST)
    alias = normalize_alias(data.alias) if data.alias else None

    # Serialize this user's creates so the quota check below is exact under
    # concurrency; the lock is released at commit/rollback.
    await repository.lock_user_link_creation(session, user.id)
    window = timedelta(seconds=settings.LINK_CREATE_WINDOW_SECONDS)
    count, oldest = await repository.recent_create_stats(session, user.id, window)
    if count >= settings.LINK_CREATE_PER_USER_LIMIT:
        await session.rollback()
        raise RateLimited(
            "rate_limited",
            "Too many links created. Try again later.",
            retry_after_seconds=_retry_after(oldest, window),
        )

    if alias is not None:
        if not await repository.claim_code(session, alias):
            await session.rollback()
            raise Conflict("alias_taken", "That alias is already taken.")
        code = alias
    else:
        for _ in range(MAX_CODE_ATTEMPTS):
            code = generate_code()
            if await repository.claim_code(session, code):
                break
        else:
            await session.rollback()
            raise RuntimeError(
                f"short code generation collided {MAX_CODE_ATTEMPTS} times in a row"
            )

    link = await repository.insert_link(
        session,
        owner_id=user.id,
        code=code,
        is_custom_alias=alias is not None,
        title=data.title,
        destination_url=destination,
    )
    out = link_out(link)
    await session.commit()
    return out


async def get_link(session: AsyncSession, user: CurrentUser, raw_id: str) -> LinkOut:
    """Raises NotFound for a malformed id, an unknown id, or another user's link."""
    link = await repository.get_owned(session, user.id, _parse_id(raw_id))
    if link is None:
        raise _not_found()
    return link_out(link)


def _encode_cursor(link: Link) -> str:
    raw = f"{link.created_at.isoformat()}|{link.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode()).decode()
        ts, _, ident = raw.partition("|")
        when = datetime.fromisoformat(ts)
        if when.tzinfo is None:  # we only ever issue aware timestamps
            raise ValueError("naive timestamp")
        # Normalizing to UTC here surfaces out-of-range values (OverflowError)
        # now, instead of as a 500 inside the DB driver.
        return when.astimezone(timezone.utc), uuid.UUID(ident)
    except (ValueError, OverflowError, binascii.Error, UnicodeError):
        raise ValidationFailed(
            "invalid_cursor",
            "The cursor is invalid.",
            errors=[{"field": "cursor", "message": "is invalid"}],
        ) from None


async def list_links(
    session: AsyncSession,
    user: CurrentUser,
    *,
    status: Literal["active", "deleted"],
    q: str | None,
    limit: int,
    cursor: str | None,
) -> LinkPage:
    after = _decode_cursor(cursor) if cursor else None
    rows = await repository.list_links(
        session, user.id, status=status, q=q or None, limit=limit, after=after
    )
    page = rows[:limit]
    next_cursor = _encode_cursor(page[-1]) if len(rows) > limit else None
    return LinkPage(items=[link_out(r) for r in page], next_cursor=next_cursor)


def _check_alias_rate(user_id: uuid.UUID) -> None:
    settings = get_settings()
    window = settings.ALIAS_CHECK_WINDOW_SECONDS
    now = time.time()
    bucket = int(now // window)
    for key in [k for k in _alias_hits if k[1] != bucket]:
        del _alias_hits[key]
    hits = _alias_hits.get((user_id, bucket), 0) + 1
    _alias_hits[(user_id, bucket)] = hits
    if hits > settings.ALIAS_CHECK_PER_USER_LIMIT:
        raise RateLimited(
            "rate_limited",
            "Too many alias checks. Try again shortly.",
            retry_after_seconds=max(1, math.ceil((bucket + 1) * window - now)),
        )


async def alias_availability(
    session: AsyncSession, user: CurrentUser, alias: str
) -> AliasAvailabilityOut:
    """Report whether ``alias`` could be used; a retired alias counts as taken."""
    _check_alias_rate(user.id)
    try:
        normalized = normalize_alias(alias)
    except ValidationFailed as exc:
        reason = "reserved" if exc.code == "reserved" else "invalid_format"
        return AliasAvailabilityOut(available=False, reason=reason)
    if await repository.code_exists(session, normalized):
        return AliasAvailabilityOut(available=False, reason="taken")
    return AliasAvailabilityOut(available=True, reason=None)


async def update_link(
    session: AsyncSession, user: CurrentUser, raw_id: str, data: UpdateLinkIn
) -> LinkOut:
    """Edit destination and/or title in one transaction.

    A changed destination appends version n+1 to the history; an unchanged one
    (same URL as current) only touches title/updated_at and creates no version.

    Raises:
        NotFound: malformed/unknown/foreign id, or the link is soft-deleted.
        Forbidden: link_disabled (an operator disabled it).
        ValidationFailed: bad destination.
        RateLimited: DESTINATION_EDIT_PER_USER_LIMIT reached in the window.
    """
    settings = get_settings()
    link_id = _parse_id(raw_id)
    new_url = (
        validate_destination(data.destination_url, settings.PUBLIC_HOST)
        if data.destination_url is not None
        else None
    )

    # Per-user lock first (exact quota under bursts), then the row lock.
    await repository.lock_user_link_edits(session, user.id)
    link = await repository.get_owned_for_update(session, user.id, link_id)
    if link is None or link.deleted_at is not None:
        await session.rollback()
        raise _not_found()
    if link.disabled_at is not None:
        await session.rollback()
        raise Forbidden("link_disabled", "This link is disabled and cannot be edited.")

    if new_url is not None and new_url != link.destination_url:
        window = timedelta(seconds=settings.DESTINATION_EDIT_WINDOW_SECONDS)
        count, oldest = await repository.recent_edit_stats(session, user.id, window)
        if count >= settings.DESTINATION_EDIT_PER_USER_LIMIT:
            await session.rollback()
            raise RateLimited(
                "rate_limited",
                "Too many destination edits. Try again later.",
                retry_after_seconds=_retry_after(oldest, window),
            )
        await repository.add_destination_version(
            session, link, url=new_url, changed_by=user.id
        )
    if "title" in data.model_fields_set:
        link.title = data.title
    await repository.touch(session, link)
    out = link_out(link)
    await session.commit()
    return out


async def link_history(
    session: AsyncSession, user: CurrentUser, raw_id: str
) -> HistoryOut:
    """Destination versions, newest first; readable for soft-deleted links too."""
    link = await repository.get_owned(session, user.id, _parse_id(raw_id))
    if link is None:
        raise _not_found()
    rows = await repository.history_rows(session, link.id)
    return HistoryOut(
        items=[
            DestinationVersionOut(
                version=v, url=u, previous_url=p, changed_by=c, created_at=t
            )
            for v, u, p, c, t in rows
        ]
    )


async def delete_link(session: AsyncSession, user: CurrentUser, raw_id: str) -> None:
    """Soft-delete (idempotent). Disabled links may be deleted too."""
    link = await repository.get_owned_for_update(session, user.id, _parse_id(raw_id))
    if link is None:
        await session.rollback()
        raise _not_found()
    await repository.mark_deleted(session, link)
    await session.commit()


async def restore_link(
    session: AsyncSession, user: CurrentUser, raw_id: str
) -> LinkOut:
    """Undo a soft-delete made within RESTORE_WINDOW; otherwise 404."""
    link = await repository.get_owned_for_update(session, user.id, _parse_id(raw_id))
    restorable = (
        link is not None
        and link.deleted_at is not None
        and link.deleted_at >= datetime.now(timezone.utc) - RESTORE_WINDOW
    )
    if link is None or not restorable:
        await session.rollback()
        raise _not_found()
    await repository.clear_deleted(session, link)
    out = link_out(link)
    await session.commit()
    return out
