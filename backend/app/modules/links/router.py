"""Links HTTP endpoints.

TEMPORARY (Task 4): only a guarded stub of GET /api/v1/links exists, so the A1
restricted-session rule can be tested. Task 7 replaces this file's contents.
"""

from fastapi import APIRouter, Depends

from app.modules.auth.public import CurrentUser, require_user

router = APIRouter(prefix="/api/v1/links", tags=["links"])


@router.get("")
async def list_links(user: CurrentUser = Depends(require_user)) -> dict:
    return {"items": [], "next_cursor": None}
