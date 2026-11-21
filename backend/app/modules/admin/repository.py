"""All SQL for admin_audit_log. Writers flush only; the service owns the commit."""

import uuid
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.admin.models import AdminAuditLog

# Arbitrary constant key serialising operator grants/revokes (bootstrap race, last-operator race).
_OPERATOR_LOCK_KEY = 0x4C46_4F50  # "LFOP"

Action = Literal[
    "link_disable",
    "link_enable",
    "user_suspend",
    "user_restore",
    "operator_grant",
    "operator_revoke",
    "password_reset",
]


async def lock_operator_changes(session: AsyncSession) -> None:
    """Transaction-scoped advisory lock: two concurrent grants/revokes queue up."""
    await session.execute(select(func.pg_advisory_xact_lock(_OPERATOR_LOCK_KEY)))


async def insert_audit(
    session: AsyncSession,
    *,
    operator_id: uuid.UUID,
    action: Action,
    target_type: Literal["link", "user"],
    target_id: uuid.UUID,
    reason: str | None,
) -> None:
    session.add(
        AdminAuditLog(
            operator_id=operator_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            reason=reason,
        )
    )
    await session.flush()
