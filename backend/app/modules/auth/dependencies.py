"""FastAPI dependencies resolving the session cookie into the current user."""

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import Forbidden
from app.modules.auth import service
from app.modules.auth.service import AuthContext, CurrentUser


async def current_auth(
    request: Request, session: AsyncSession = Depends(get_session)
) -> AuthContext:
    """401 not_authenticated unless the lf_session cookie names a valid session."""
    token = request.cookies.get(service.SESSION_COOKIE)
    return await service.resolve_session(session, token)


async def require_user_allow_pending(
    ctx: AuthContext = Depends(current_auth),
) -> CurrentUser:
    """Any logged-in user, pending-deletion included (A1: /me, cancel, logout)."""
    return ctx.user


async def require_user(ctx: AuthContext = Depends(current_auth)) -> CurrentUser:
    """A logged-in active user. Pending deletion -> 403 (A1 restricted session)."""
    if ctx.user.status == "pending_deletion":
        raise Forbidden(
            "account_pending_deletion",
            "Your account is scheduled for deletion. Restore it to continue.",
        )
    return ctx.user
