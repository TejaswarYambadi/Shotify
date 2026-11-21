"""Admin operations: validate the operator, change state, audit, commit - in ONE transaction.

Per R6 the auth/links public writers only flush, so this service owns the commit: the
change and its admin_audit_log row become durable together or not at all (spec 11).
An idempotent no-op (already in the requested state) writes nothing and returns
``changed=False``; the CLI maps it to exit 0.

No SQL or CLI concerns live here: SQL is in repository.py, I/O in cli.py.
"""

import secrets
import string
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.admin import repository
from app.modules.auth import public as auth
from app.modules.links import public as links

MAX_REASON = 500
TEMP_PASSWORD_LENGTH = 16
_PASSWORD_ALPHABET = string.ascii_letters + string.digits


class AdminError(Exception):
    """Expected failure; ``exit_code`` is the CLI process exit status."""

    exit_code = 2


class TargetNotFound(AdminError):
    """The link or user named on the command line does not exist (exit 1)."""

    exit_code = 1


class Refused(AdminError):
    """Unauthorized operator or invalid state (exit 2)."""

    exit_code = 2


@dataclass(frozen=True, slots=True)
class Outcome:
    message: str
    changed: bool = True
    secret: str | None = None  # reset-password only; printed once, never logged


def normalize_reason(reason: str | None, *, required: bool) -> str | None:
    """Strip and validate the free-text reason (<= 500 chars, matches the DB CHECK).

    Raises:
        Refused: blank when required, or longer than 500 characters (never truncated).
    """
    text = (reason or "").strip()
    if not text:
        if required:
            raise Refused("A non-empty --reason is required.")
        return None
    if len(text) > MAX_REASON:
        raise Refused(f"--reason must be at most {MAX_REASON} characters, got {len(text)}.")
    return text


async def _require_operator(session: AsyncSession, email: str) -> auth.CurrentUser:
    """The acting operator must be an ACTIVE user with is_operator (layer 2 of spec 11)."""
    user = await auth.get_user_by_email(session, email)
    if user is None or user.status != "active" or not user.is_operator:
        raise Refused("--operator must be an active user with the operator role.")
    return user


async def _find_user(session: AsyncSession, email: str) -> auth.CurrentUser:
    user = await auth.get_user_by_email(session, email)
    if user is None:
        raise TargetNotFound("User not found.")
    return user


async def _find_link(session: AsyncSession, code: str) -> links.LinkAdminView:
    link = await links.get_link_by_code(session, code)
    if link is None:
        raise TargetNotFound("Link not found.")
    return link


async def make_operator(
    session: AsyncSession, email: str, operator_email: str | None, reason: str | None
) -> Outcome:
    reason = normalize_reason(reason, required=False)
    await repository.lock_operator_changes(session)
    actor: auth.CurrentUser | None = None
    if operator_email is None:
        # Bootstrap is gated on ACTIVE operators: if every operator is suspended (or
        # pending deletion) nobody could act, so bootstrap doubles as the recovery path.
        if await auth.count_active_operators(session) > 0:
            raise Refused("An active operator already exists; pass --operator <email>.")
    else:
        actor = await _require_operator(session, operator_email)
    target = await _find_user(session, email)
    if target.is_operator:
        return Outcome("User is already an operator; nothing changed.", changed=False)
    if target.status != "active":
        raise Refused(f"Only an active user can become an operator (status: {target.status}).")
    await auth.set_operator(session, target.id, True)
    await repository.insert_audit(
        session,
        operator_id=(actor or target).id,  # bootstrap: the new operator is actor and target
        action="operator_grant",
        target_type="user",
        target_id=target.id,
        reason=reason,
    )
    await session.commit()
    return Outcome("Operator role granted.")


async def revoke_operator(
    session: AsyncSession, email: str, operator_email: str, reason: str | None
) -> Outcome:
    reason = normalize_reason(reason, required=True)
    await repository.lock_operator_changes(session)
    actor = await _require_operator(session, operator_email)
    target = await _find_user(session, email)
    if not target.is_operator:
        return Outcome("User is not an operator; nothing changed.", changed=False)
    # Only ACTIVE operators can act; revoking an inactive one never reduces that count.
    if target.status == "active" and await auth.count_active_operators(session) <= 1:
        raise Refused("Refusing to revoke the last remaining active operator.")
    await auth.set_operator(session, target.id, False)
    await repository.insert_audit(
        session,
        operator_id=actor.id,
        action="operator_revoke",
        target_type="user",
        target_id=target.id,
        reason=reason,
    )
    await session.commit()
    return Outcome("Operator role revoked.")


async def reset_password(
    session: AsyncSession, email: str, operator_email: str, reason: str | None
) -> Outcome:
    reason = normalize_reason(reason, required=True)
    actor = await _require_operator(session, operator_email)
    target = await _find_user(session, email)
    temp = "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(TEMP_PASSWORD_LENGTH))
    await auth.set_password(session, target.id, temp)
    await auth.revoke_all_sessions(session, target.id)
    await repository.insert_audit(
        session,
        operator_id=actor.id,
        action="password_reset",
        target_type="user",
        target_id=target.id,
        reason=reason,
    )
    await session.commit()
    return Outcome("Password reset; all sessions revoked.", secret=temp)


async def _set_link_disabled(
    session: AsyncSession, code: str, operator_email: str, reason: str | None, disable: bool
) -> Outcome:
    reason = normalize_reason(reason, required=True)
    actor = await _require_operator(session, operator_email)
    link = await _find_link(session, code)
    if disable and link.status == "deleted":
        raise Refused("Link is deleted by its owner; it cannot be disabled.")
    if disable and link.status == "disabled":
        return Outcome("Link is already disabled; nothing changed.", changed=False)
    if not disable and link.status != "disabled":
        return Outcome("Link is not disabled; nothing changed.", changed=False)
    if not await links.set_disabled(session, link.id, disable):
        raise TargetNotFound("Link not found.")  # deleted between read and write
    await repository.insert_audit(
        session,
        operator_id=actor.id,
        action="link_disable" if disable else "link_enable",
        target_type="link",
        target_id=link.id,
        reason=reason,
    )
    await session.commit()
    if disable:
        return Outcome("Link disabled.")
    if link.is_deleted:
        return Outcome(
            "Link enabled, but it is also deleted by its owner, so it still answers 410."
        )
    return Outcome("Link enabled.")


async def disable_link(
    session: AsyncSession, code: str, operator_email: str, reason: str | None
) -> Outcome:
    return await _set_link_disabled(session, code, operator_email, reason, True)


async def enable_link(
    session: AsyncSession, code: str, operator_email: str, reason: str | None
) -> Outcome:
    return await _set_link_disabled(session, code, operator_email, reason, False)


async def _set_user_suspended(
    session: AsyncSession, email: str, operator_email: str, reason: str | None, suspend: bool
) -> Outcome:
    reason = normalize_reason(reason, required=True)
    if suspend:
        # Same lock as grant/revoke: concurrent suspends cannot both pass the guard below.
        await repository.lock_operator_changes(session)
    actor = await _require_operator(session, operator_email)
    target = await _find_user(session, email)
    if (
        suspend
        and target.status == "active"
        and target.is_operator
        and await auth.count_active_operators(session) <= 1
    ):
        raise Refused("Refusing to suspend the last remaining active operator.")
    if target.status == "pending_deletion":
        # auth.set_status would silently cancel the user's pending deletion.
        raise Refused("User has a pending account deletion; refusing to change status.")
    wanted = "suspended" if suspend else "active"
    if target.status == wanted:
        return Outcome(f"User is already {wanted}; nothing changed.", changed=False)
    await auth.set_status(session, target.id, wanted)  # suspending also revokes sessions
    await repository.insert_audit(
        session,
        operator_id=actor.id,
        action="user_suspend" if suspend else "user_restore",
        target_type="user",
        target_id=target.id,
        reason=reason,
    )
    await session.commit()
    return Outcome("User suspended; sessions revoked." if suspend else "User restored.")


async def suspend_user(
    session: AsyncSession, email: str, operator_email: str, reason: str | None
) -> Outcome:
    return await _set_user_suspended(session, email, operator_email, reason, True)


async def restore_user(
    session: AsyncSession, email: str, operator_email: str, reason: str | None
) -> Outcome:
    return await _set_user_suspended(session, email, operator_email, reason, False)


async def show_link(session: AsyncSession, code: str) -> str:
    """Read-only, unaudited: status and destination history for investigations."""
    link = await _find_link(session, code)
    versions = await links.history(session, link.id)
    lines = [
        f"code: {link.code}",
        f"link_id: {link.id}",
        f"owner_id: {link.owner_id}",
        f"status: {link.status}"
        + (" (also deleted by owner)" if link.is_disabled and link.is_deleted else ""),
        f"destination: {link.destination_url}",
        f"version: {link.destination_version}",
        "history (newest first):",
    ]
    lines += [
        f"  v{v.version} {v.created_at.isoformat()} changed_by={v.changed_by} {v.url}"
        for v in versions
    ]
    return "\n".join(lines)

