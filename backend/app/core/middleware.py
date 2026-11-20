"""Pure-ASGI middleware: request id, access log + 500 safety net, origin check."""

import logging
import re
import time
import uuid

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import internal_error_response, problem_response
from app.core.logging import request_id_var

logger = logging.getLogger("linkforge.access")
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_STATE_CHANGING = {"POST", "PUT", "PATCH", "DELETE"}


class RequestIdMiddleware:
    """Keep a valid incoming X-Request-ID or mint one; expose it via contextvar + header."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = Headers(scope=scope).get("x-request-id", "")
        rid = incoming if _VALID_REQUEST_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(rid)

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Request-ID"] = rid
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            request_id_var.reset(token)


class AccessLogMiddleware:
    """One JSON access record per request; also the generic-500 handler.

    Logs method, route template, status, duration and request id. Never the client IP.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()
        status = 500
        started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status, started
            if message["type"] == "http.response.start":
                status = message["status"]
                started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:  # the 500 handler: log the traceback, return a generic body
            logger.error("unhandled exception", exc_info=True)
            if started:
                raise  # response already partly sent; cannot replace it
            status = 500
            await internal_error_response()(scope, receive, send_wrapper)
        finally:
            route = scope.get("route")
            logger.info(
                "request",
                extra={
                    "method": scope["method"],
                    # template, not the raw path: bounded cardinality, no codes/aliases
                    "route": getattr(route, "path", "unmatched"),
                    "status": status,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 2),
                },
            )


class OriginCheckMiddleware:
    """CSRF defence: state-changing /api/ requests must carry Origin == ALLOWED_ORIGIN."""

    def __init__(self, app: ASGIApp, allowed_origin: str) -> None:
        self.app = app
        self.allowed_origin = allowed_origin

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope["method"] in _STATE_CHANGING
            and scope["path"].startswith("/api/")
            and Headers(scope=scope).get("origin") != self.allowed_origin
        ):
            response = problem_response(
                403, "origin_mismatch", "Request origin is not allowed."
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
