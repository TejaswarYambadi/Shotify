import io
import json
import logging

import httpx
import pytest
import pytest_asyncio
from fastapi import Query

from app.core.errors import Conflict, RateLimited
from app.core.logging import configure_logging, remove_logging_handler


@pytest_asyncio.fixture
async def client_with_raising_route(client):
    """The shared client plus throwaway routes (test-only, not in production code)."""
    app = client.app

    async def boom_conflict():
        raise Conflict("alias_taken", "The alias is in use.")

    async def boom_unknown():
        raise RuntimeError("secret internal detail")

    async def boom_rate():
        raise RateLimited("rate_limited", "Slow down.", retry_after_seconds=42)

    async def needs_int(n: int = Query(...), m: int = Query(...)):
        return {"n": n}

    app.add_api_route("/boom-conflict", boom_conflict)
    app.add_api_route("/boom-unknown", boom_unknown)
    app.add_api_route("/boom-rate", boom_rate)
    app.add_api_route("/needs-int", needs_int)
    # The redirect catch-all /{code} is registered last; test routes must precede it.
    added = app.router.routes[-4:]
    del app.router.routes[-4:]
    app.router.routes[0:0] = added
    return client


class JsonLogs:
    def __init__(self, buf: io.StringIO):
        self._buf = buf

    @property
    def text(self) -> str:
        return self._buf.getvalue()

    def records(self) -> list[dict]:
        return [json.loads(line) for line in self.text.splitlines() if line.strip()]


@pytest.fixture
def caplog_json(client):
    """Capture the JSON log output (depends on client so create_app ran first)."""
    buf = io.StringIO()
    handler = configure_logging(stream=buf)
    yield JsonLogs(buf)
    remove_logging_handler(handler)


async def test_app_error_renders_problem_details(client_with_raising_route):
    r = await client_with_raising_route.get("/boom-conflict")
    body = r.json()
    assert r.status_code == 409
    assert r.headers["content-type"].startswith("application/problem+json")
    assert body["status"] == 409 and body["code"] == "alias_taken"
    assert body["type"] == "https://linkforge.local/errors/alias_taken"
    assert body["detail"] == "The alias is in use."
    assert body["request_id"] == r.headers["X-Request-ID"]


async def test_rate_limited_sets_retry_after(client_with_raising_route):
    r = await client_with_raising_route.get("/boom-rate")
    assert r.status_code == 429 and r.headers["Retry-After"] == "42"


async def test_validation_error_returns_all_field_errors(client_with_raising_route):
    r = await client_with_raising_route.get("/needs-int?n=abc")
    body = r.json()
    assert r.status_code == 422 and body["code"] == "validation_failed"
    assert {e["field"] for e in body["errors"]} == {"n", "m"}


async def test_unknown_route_is_problem_details(client):
    r = await client.get("/nope")
    assert r.status_code == 404 and r.json()["code"] == "not_found"


async def test_unknown_exception_returns_generic_500_without_details(
    client_with_raising_route, caplog_json
):
    r = await client_with_raising_route.get("/boom-unknown")
    body = r.json()
    assert r.status_code == 500 and body["code"] == "internal_error"
    assert "Traceback" not in r.text and "secret internal detail" not in r.text
    assert body["request_id"] == r.headers["X-Request-ID"]
    # the traceback is logged server-side, tagged with the request id
    errors = [x for x in caplog_json.records() if x["levelname"] == "ERROR"]
    assert errors and errors[0]["request_id"] == body["request_id"]
    assert "secret internal detail" in errors[0]["exc_info"]


async def test_request_id_is_generated_and_echoed(client):
    r = await client.get("/health/live")
    assert len(r.headers["X-Request-ID"]) >= 8


async def test_valid_incoming_request_id_is_kept(client):
    r = await client.get("/health/live", headers={"X-Request-ID": "abc-12345678"})
    assert r.headers["X-Request-ID"] == "abc-12345678"


@pytest.mark.parametrize("bad", ["../../etc", "short", "x" * 65, "has space here1"])
async def test_invalid_incoming_request_id_is_replaced(client, bad):
    r = await client.get("/health/live", headers={"X-Request-ID": bad})
    assert r.headers["X-Request-ID"] != bad and len(r.headers["X-Request-ID"]) >= 8


async def test_post_with_foreign_origin_returns_403(client):
    r = await client.post("/api/v1/x", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and r.json()["code"] == "origin_mismatch"
    assert r.json()["request_id"] == r.headers["X-Request-ID"]


async def test_delete_without_origin_returns_403(client):
    bare = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=client.app), base_url="http://testserver"
    )
    async with bare:
        r = await bare.delete("/api/v1/x")
    assert r.status_code == 403 and r.json()["code"] == "origin_mismatch"


async def test_post_with_allowed_origin_passes_the_check(client):
    r = await client.post("/api/v1/x")  # default Origin header; route doesn't exist
    assert r.status_code == 404


async def test_get_with_foreign_origin_is_allowed(client):
    r = await client.get("/health/live", headers={"Origin": "https://evil.example"})
    assert r.status_code == 200


async def test_post_outside_api_is_not_origin_checked(client):
    r = await client.post("/health/live", headers={"Origin": "https://evil.example"})
    assert r.status_code == 405  # method not allowed, not 403


async def test_access_log_has_fields_and_route_template(client, caplog_json):
    r = await client.get("/health/live")
    rec = next(x for x in caplog_json.records() if x.get("route") == "/health/live")
    assert rec["method"] == "GET" and rec["status"] == 200
    assert isinstance(rec["duration_ms"], (int, float))
    assert rec["request_id"] == r.headers["X-Request-ID"]


async def test_access_log_never_contains_client_ip(client, caplog_json):
    await client.get("/health/live", headers={"X-Real-IP": "203.0.113.9"})
    await client.get("/nope", headers={"X-Forwarded-For": "203.0.113.9"})
    assert caplog_json.records()
    assert "203.0.113.9" not in caplog_json.text


async def test_readiness_failure_is_logged_as_warning(client, broken_db, caplog):
    with caplog.at_level(logging.WARNING, logger="app.core.health"):
        r = await client.get("/health/ready")
    assert r.status_code == 503
    assert any(
        rec.levelno == logging.WARNING and rec.message == "readiness check failed"
        for rec in caplog.records
    )
