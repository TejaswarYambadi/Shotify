"""auth's public contract: the ONLY auth module other modules may import (spec 5.3).

Also published (as database schema, not Python): the read-only view
``auth_user_status (user_id, is_active)``, joined by links.resolve_code().

Every function takes the AsyncSession first. Write functions execute only and never
commit (R6): the caller owns the transaction, so changes compose atomically with
the caller's other writes (audit rows, link purges) and batches can be rolled back.
"""

from app.modules.auth.dependencies import require_user, require_user_allow_pending
from app.modules.auth.service import (
    CurrentUser,
    count_active_operators,
    count_operators,
    delete_expired,
    get_user_by_email,
    lock_due_user,
    purge_user,
    revoke_all_sessions,
    set_operator,
    set_password,
    set_status,
    users_due_for_purge,
)

AUTH_USER_STATUS_VIEW = "auth_user_status"

__all__ = [
    "AUTH_USER_STATUS_VIEW",
    "CurrentUser",
    "count_active_operators",
    "count_operators",
    "delete_expired",
    "get_user_by_email",
    "lock_due_user",
    "purge_user",
    "require_user",
    "require_user_allow_pending",
    "revoke_all_sessions",
    "set_operator",
    "set_password",
    "set_status",
    "users_due_for_purge",
]
