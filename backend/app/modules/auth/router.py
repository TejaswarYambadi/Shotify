"""Auth HTTP endpoints: parse, call the service, shape the response."""

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.security import client_ip
from app.modules.auth import service
from app.modules.auth.schemas import MessageOut, RegisterIn

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

REGISTER_MESSAGE = "Registration received. Log in to continue."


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
