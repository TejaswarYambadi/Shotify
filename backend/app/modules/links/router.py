"""Links HTTP endpoints: parse, call the service, shape the response."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.modules.auth.public import CurrentUser, require_user
from app.modules.links import service
from app.modules.links.schemas import (
    AliasAvailabilityOut,
    CreateLinkIn,
    HistoryOut,
    LinkOut,
    LinkPage,
    UpdateLinkIn,
)

router = APIRouter(prefix="/api/v1", tags=["links"])


@router.post("/links", status_code=status.HTTP_201_CREATED, response_model=LinkOut)
async def create_link(
    data: CreateLinkIn,
    user: CurrentUser = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> LinkOut:
    return await service.create_link(session, user, data)


@router.get("/links", response_model=LinkPage)
async def list_links(
    status_: Annotated[Literal["active", "deleted"], Query(alias="status")] = "active",
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: str | None = None,
    user: CurrentUser = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> LinkPage:
    return await service.list_links(
        session, user, status=status_, q=q, limit=limit, cursor=cursor
    )


# The path id is a plain str so a malformed UUID is a 404, not a 422.
@router.get("/links/{link_id}", response_model=LinkOut)
async def get_link(
    link_id: str,
    user: CurrentUser = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> LinkOut:
    return await service.get_link(session, user, link_id)


@router.get("/aliases/{alias}/availability", response_model=AliasAvailabilityOut)
async def alias_availability(
    alias: str,
    user: CurrentUser = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> AliasAvailabilityOut:
    return await service.alias_availability(session, user, alias)


@router.patch("/links/{link_id}", response_model=LinkOut)
async def update_link(
    link_id: str,
    data: UpdateLinkIn,
    user: CurrentUser = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> LinkOut:
    return await service.update_link(session, user, link_id, data)


@router.get("/links/{link_id}/history", response_model=HistoryOut)
async def link_history(
    link_id: str,
    user: CurrentUser = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> HistoryOut:
    return await service.link_history(session, user, link_id)


@router.delete("/links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_link(
    link_id: str,
    user: CurrentUser = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await service.delete_link(session, user, link_id)


@router.post("/links/{link_id}/restore", response_model=LinkOut)
async def restore_link(
    link_id: str,
    user: CurrentUser = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> LinkOut:
    return await service.restore_link(session, user, link_id)
