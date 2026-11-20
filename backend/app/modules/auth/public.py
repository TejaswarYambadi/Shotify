"""auth's public contract: the ONLY auth module other modules may import (spec 5.3).

Also published (as database schema, not Python): the read-only view
``auth_user_status (user_id, is_active)``, joined by links.resolve_code().
"""

from app.modules.auth.dependencies import require_user, require_user_allow_pending
from app.modules.auth.service import CurrentUser

AUTH_USER_STATUS_VIEW = "auth_user_status"

__all__ = [
    "AUTH_USER_STATUS_VIEW",
    "CurrentUser",
    "require_user",
    "require_user_allow_pending",
]
