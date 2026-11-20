"""auth's public contract: the ONLY auth module other modules may import (spec 5.3).

Also published (as database schema, not Python): the read-only view
``auth_user_status (user_id, is_active)``, joined by links.resolve_code().
Session/current-user helpers are added here in later tasks.
"""

AUTH_USER_STATUS_VIEW = "auth_user_status"

__all__ = ["AUTH_USER_STATUS_VIEW"]
