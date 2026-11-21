"""Auth HTTP endpoints: parse, call the service, shape the response."""

from typing import Any

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session
from app.core.security import client_ip
from app.modules.auth import service
from app.modules.auth.dependencies import context_active, context_allow_pending
from app.modules.auth.schemas import (
    ChangePasswordIn,
    DeletionRequestIn,
    LoginIn,
    MeOut,
    MessageOut,
    RegisterIn,
)
from app.modules.auth.service import AuthContext

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
me_router = APIRouter(prefix="/api/v1", tags=["auth"])

REGISTER_MESSAGE = "Registration received. Log in to continue."
DELETION_MESSAGE = "Account scheduled for deletion. Log in within 30 days to cancel."


def _me(ctx: AuthContext) -> MeOut:
    u = ctx.user
    return MeOut(
        id=u.id,
        name=u.name,
        email=u.email,
        status=u.status,
        deletion_scheduled_for=ctx.deletion_scheduled_for,
    )


def _cookie_attrs() -> dict[str, Any]:
    # Spec 9.1: HttpOnly, SameSite=Lax, Path=/, Secure from config.
    return {
        "path": "/",
        "httponly": True,
        "samesite": "lax",
        "secure": get_settings().COOKIE_SECURE,
    }


@router.post(
    "/register", status_code=status.HTTP_202_ACCEPTED, response_model=MessageOut
)
async def register(
    data: RegisterIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> MessageOut:
    """Same 202 and message whether the email is new or taken; never sets a cookie."""
    await service.register(session, data, client_ip(request))
    return MessageOut(message=REGISTER_MESSAGE)


@router.post("/login", response_model=MeOut)
async def login(
    data: LoginIn,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> MeOut:
    """200 + session cookie, or the same generic 401 for every kind of failure."""
    result = await service.login(session, data, client_ip(request))
    response.set_cookie(
        service.SESSION_COOKIE,
        result.token,
        max_age=int(service.SESSION_LIFETIME.total_seconds()),
        **_cookie_attrs(),
    )
    return _me(result.context)


def _clear_cookie(response: Response) -> None:
    response.delete_cookie(service.SESSION_COOKIE, **_cookie_attrs())


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request, session: AsyncSession = Depends(get_session)
) -> Response:
    """Idempotent: revoke the cookie's session if any, always 204 and clear the cookie."""
    await service.logout(session, request.cookies.get(service.SESSION_COOKIE))
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_cookie(response)
    return response


@me_router.get("/me", response_model=MeOut)
async def me(ctx: AuthContext = Depends(context_allow_pending)) -> MeOut:
    """The current user; works for pending-deletion users too (A1)."""
    return _me(ctx)


@me_router.post("/me/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    data: ChangePasswordIn,
    request: Request,
    ctx: AuthContext = Depends(context_active),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Change password; this session stays, all other sessions are revoked."""
    await service.change_password(session, ctx, data, client_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@me_router.post(
    "/me/deletion-request",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=MessageOut,
)
async def request_deletion(
    data: DeletionRequestIn,
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(context_active),
    session: AsyncSession = Depends(get_session),
) -> MessageOut:
    """Schedule deletion in 30 days; every session is revoked, so clear the cookie."""
    await service.request_deletion(session, ctx, data, client_ip(request))
    _clear_cookie(response)
    return MessageOut(message=DELETION_MESSAGE)


@me_router.delete("/me/deletion-request", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_deletion(
    ctx: AuthContext = Depends(context_allow_pending),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Restore a pending-deletion account (204 no-op when it is not pending).

    403 ``deletion_window_expired`` once the request is 30+ days old (spec 6.4).
    """
    await service.cancel_deletion(session, ctx.user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
