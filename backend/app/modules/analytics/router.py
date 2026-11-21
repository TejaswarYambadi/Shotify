"""Analytics reporting endpoints: parse, call the service, shape the response."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import NotFound, ValidationFailed
from app.modules.analytics import service
from app.modules.analytics.schemas import AnalyticsOut, LinkSummariesOut
from app.modules.links.public import CurrentUser, require_user

router = APIRouter(prefix="/api/v1", tags=["analytics"])


# The path id is a plain str so a malformed UUID is a 404 (as in links), not a 422.
@router.get("/links/{link_id}/analytics", response_model=AnalyticsOut)
async def link_analytics(
    link_id: str,
    range_: Annotated[Literal["7d", "30d", "90d", "12m"], Query(alias="range")] = "30d",
    include_bots: bool = False,
    user: CurrentUser = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> AnalyticsOut:
    try:
        parsed = uuid.UUID(link_id)
    except ValueError:
        raise NotFound("link_not_found", "Link not found.") from None
    return await service.link_report(
        session, user.id, parsed, range_, include_bots=include_bots
    )


@router.get("/analytics/link-summaries", response_model=LinkSummariesOut)
async def link_summaries(
    link_ids: Annotated[str, Query(description="Comma-separated link UUIDs (max 100)")],
    user: CurrentUser = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> LinkSummariesOut:
    parts = [p.strip() for p in link_ids.split(",") if p.strip()]
    if len(parts) > service.MAX_SUMMARY_IDS:
        raise ValidationFailed(
            "too_many_link_ids", f"At most {service.MAX_SUMMARY_IDS} link ids per request."
        )
    try:
        ids = [uuid.UUID(p) for p in parts]
    except ValueError:
        raise ValidationFailed("invalid_link_id", "link_ids must be UUIDs.") from None
    return await service.link_summaries(session, user.id, ids)
