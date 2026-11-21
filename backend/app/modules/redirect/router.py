"""Public redirect: GET/HEAD /{code} (spec 6.1). The hot path.

Owns no tables and performs no writes. Registered LAST in create_app so
/api, /health and the docs routes match first. Error choice: 404 uses the
standard Problem Details body (consistent with the API); 410 is a static HTML
page that never reveals why the link is unavailable.
"""

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import sqlalchemy.exc
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import NotFound
from app.core.security import client_ip
from app.modules.analytics import public as analytics
from app.modules.links import public as links

router = APIRouter(include_in_schema=False)
logger = logging.getLogger(__name__)

# Raised while ACQUIRING a connection: pool checkout timeout (sqlalchemy TimeoutError),
# a driver connect error SQLAlchemy wraps (DBAPIError), or a raw socket error /
# connect timeout from asyncpg (OSError; builtin TimeoutError is an OSError).
_ACQUIRE_ERRORS = (sqlalchemy.exc.TimeoutError, sqlalchemy.exc.DBAPIError, OSError)

_CODE_RE = re.compile(r"[a-z0-9-]{1,50}")
# Loaded once at import, not per request.
_UNAVAILABLE_HTML = (Path(__file__).with_name("unavailable.html")).read_text("utf-8")
_NO_STORE = {"Cache-Control": "no-store"}
# Keep URL syntax characters; percent-encode anything else (non-ASCII, spaces, CR/LF)
# so the Location header is always valid latin-1 and cannot inject headers.
_LOCATION_SAFE = "!#$%&'()*+,/:;=?@[]~-._"


@router.api_route("/", methods=["GET", "HEAD"])
async def root() -> Response:
    return Response(status_code=302, headers={"Location": "/app/", **_NO_STORE})


@router.api_route("/{code}", methods=["GET", "HEAD"])
@router.api_route("/{code}/", methods=["GET", "HEAD"])
async def redirect(
    code: str,
    request: Request,
    background_tasks: BackgroundTasks,
    # scope="function": the session closes when the handler returns, BEFORE the
    # background click task runs (default request scope would hold the pooled
    # connection idle-in-transaction until record_click finishes).
    session: AsyncSession = Depends(get_session, scope="function"),
) -> Response:
    code = code.lower()
    if not _CODE_RE.fullmatch(code):
        raise NotFound("not_found", "Short link not found.")  # no DB access

    # Acquire the connection explicitly so ONLY acquisition failures (pool checkout
    # timeout, refused/failed connect) become a retryable 503; errors from the
    # query itself keep the generic 500 path.
    try:
        await session.connection()
    except _ACQUIRE_ERRORS as exc:
        logger.warning("redirect_db_unavailable", extra={"error_type": type(exc).__name__})
        return Response(
            "Service temporarily unavailable. Please retry.\n",
            status_code=503,
            media_type="text/plain",
            headers={"Retry-After": "1", **_NO_STORE},
        )

    result = await links.resolve_code(session, code)
    if isinstance(result, links.Target):
        if request.method == "GET":  # HEAD never records a click
            background_tasks.add_task(
                analytics.record_click,
                analytics.ClickInput(
                    link_id=result.link_id,
                    version=result.version,
                    ip=client_ip(request),
                    user_agent=request.headers.get("user-agent"),
                    referer=request.headers.get("referer"),
                    clicked_at=datetime.now(timezone.utc),
                ),
            )
        return Response(
            status_code=302,
            headers={"Location": quote(result.url, safe=_LOCATION_SAFE), **_NO_STORE},
            background=background_tasks,
        )
    if isinstance(result, links.Unavailable):
        return Response(
            _UNAVAILABLE_HTML,
            status_code=410,
            media_type="text/html",
            headers=_NO_STORE,
            background=background_tasks,
        )
    raise NotFound("not_found", "Short link not found.")
