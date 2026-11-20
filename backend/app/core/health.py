import asyncio
import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready", response_model=None)
async def ready(session: AsyncSession = Depends(get_session)):
    """Readiness: the DB must answer SELECT 1 within 2 seconds."""
    try:
        async with asyncio.timeout(2):
            await session.execute(text("SELECT 1"))
    except Exception:  # any DB failure or timeout means not ready
        logger.warning("readiness check failed", exc_info=True)
        return JSONResponse(
            status_code=503, content={"status": "unavailable", "database": "unreachable"}
        )
    return {"status": "ok", "database": "ok"}
