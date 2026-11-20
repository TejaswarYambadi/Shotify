"""Public redirect hot path: GET/HEAD /{code} (spec 6.1)."""

import pytest
from sqlalchemy import text

from app.modules import analytics  # noqa: F401  (ensures package import)
from app.modules.analytics import public as analytics_public

URL = "https://example.com/landing?x=1"


@pytest.fixture
def spy_record_click(monkeypatch):
    calls = []

    async def _spy(data):
        calls.append(data)

    monkeypatch.setattr(analytics_public, "record_click", _spy)
    return calls


async def _user(db, email="owner@x.io", status="active") -> str:
    """Insert a user row directly (no login needed for the public route)."""
    row = await db.execute(
        text(
            "INSERT INTO users (name, email, password_hash, status, deletion_requested_at) "
            "VALUES ('Ada', :e, 'x', :s, CASE WHEN :s = 'pending_deletion' THEN now() END) "
            "RETURNING id"
        ),
        {"e": email, "s": status},
    )
    return str(row.scalar_one())


async def _link(db, owner, code, *, deleted=False, disabled=False, url=URL) -> str:
    await db.execute(text("INSERT INTO short_codes (code) VALUES (:c)"), {"c": code})
    row = await db.execute(
        text(
            "INSERT INTO links (owner_id, code, is_custom_alias, destination_url, "
            "deleted_at, disabled_at) VALUES (:o, :c, false, :u, "
            "CASE WHEN :d THEN now() END, CASE WHEN :x THEN now() END) RETURNING id"
        ),
        {"o": owner, "c": code, "u": url, "d": deleted, "x": disabled},
    )
    return str(row.scalar_one())


@pytest.fixture
async def link(db_session):
    owner = await _user(db_session)
    link_id = await _link(db_session, owner, "spring-sale")
    return type("L", (), {"id": link_id, "destination_url": URL})


async def test_active_code_redirects_302_with_no_store(client, link):
    r = await client.get("/spring-sale", follow_redirects=False)
    assert (r.status_code, r.headers["location"], r.headers["cache-control"]) == (
        302,
        link.destination_url,
        "no-store",
    )
    assert r.content == b""


@pytest.mark.parametrize("path", ["/SPRING-SALE", "/spring-sale/"])
async def test_case_and_trailing_slash_variants_redirect(client, link, path):
    r = await client.get(path, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == URL


@pytest.mark.parametrize("path", ["/sa%20le", "/a.b", "/" + "x" * 51])
async def test_non_matching_paths_return_404_not_500(client, path):
    r = await client.get(path, follow_redirects=False)
    assert r.status_code == 404


async def test_invalid_code_never_touches_the_db(client, broken_db):
    # broken_db makes any DB access raise; a non-matching code must still be a clean 404.
    assert (await client.get("/a.b")).status_code == 404


async def test_unknown_code_returns_404(client):
    r = await client.get("/nope-nope")
    assert r.status_code == 404 and r.json()["code"] == "not_found"


@pytest.mark.parametrize(
    "state",
    [
        "deleted",
        "disabled",
        "owner_suspended",
        "owner_pending_deletion",
        "retired",
        "code_without_link",
    ],
)
async def test_unavailable_states_return_410_generic_page(client, db_session, state):
    owner_status = {
        "owner_suspended": "suspended",
        "owner_pending_deletion": "pending_deletion",
    }.get(state, "active")
    owner = await _user(db_session, status=owner_status)
    if state == "code_without_link":
        await db_session.execute(text("INSERT INTO short_codes (code) VALUES ('gone-code')"))
    else:
        await _link(
            db_session,
            owner,
            "gone-code",
            deleted=state == "deleted",
            disabled=state == "disabled",
        )
        if state == "retired":
            await db_session.execute(
                text("UPDATE short_codes SET retired_at = now() WHERE code = 'gone-code'")
            )
    r = await client.get("/gone-code", follow_redirects=False)
    assert r.status_code == 410
    assert "This link is unavailable" in r.text
    assert r.headers["content-type"] == "text/html; charset=utf-8"
    assert r.headers["cache-control"] == "no-store"
    low = r.text.lower()
    for word in ("deleted", "disabled", "suspended", "retired", "pending", "owner", "without"):
        assert word not in low


async def test_get_schedules_click_with_request_metadata(client, link, spy_record_click):
    await client.get(
        "/spring-sale",
        headers={"User-Agent": "UA/1", "Referer": "https://ref.example/", "X-Real-IP": "9.9.9.9"},
    )
    assert len(spy_record_click) == 1
    c = spy_record_click[0]
    assert str(c.link_id) == link.id and c.version == 1
    assert (c.ip, c.user_agent, c.referer) == ("9.9.9.9", "UA/1", "https://ref.example/")
    assert c.clicked_at.tzinfo is not None


async def test_head_returns_same_status_and_records_no_click(client, link, spy_record_click):
    r = await client.head("/spring-sale", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == URL
    assert spy_record_click == []


async def test_unavailable_and_unknown_record_no_click(client, db_session, spy_record_click):
    owner = await _user(db_session)
    await _link(db_session, owner, "off-link", disabled=True)
    assert (await client.get("/off-link")).status_code == 410
    assert (await client.get("/unknown-x")).status_code == 404
    assert spy_record_click == []


async def test_root_redirects_to_app(client):
    r = await client.get("/", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/app/"


async def test_existing_routes_still_match_before_redirect(client):
    assert (await client.get("/health/live")).json() == {"status": "ok"}
    r = await client.get("/api/v1/xyz")
    assert r.status_code == 404 and r.json()["code"] == "not_found"  # no redirect/410


async def test_redirect_after_destination_edit_uses_new_url(client, spy_record_click):
    pw = "correct-pass-1"
    email = "editor@x.io"
    assert (
        await client.post(
            "/api/v1/auth/register", json={"name": "Ed", "email": email, "password": pw}
        )
    ).status_code == 202
    assert (
        await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    ).status_code == 200
    made = (
        await client.post(
            "/api/v1/links", json={"destination_url": "https://example.com/one", "alias": "edit-me"}
        )
    ).json()
    assert (await client.get("/edit-me")).headers["location"] == "https://example.com/one"
    r = await client.patch(
        f"/api/v1/links/{made['id']}", json={"destination_url": "https://example.com/two"}
    )
    assert r.status_code == 200
    r = await client.get("/edit-me")
    assert r.headers["location"] == "https://example.com/two"
    assert spy_record_click[-1].version == 2


async def test_non_ascii_destination_is_percent_encoded_not_500(client, db_session):
    owner = await _user(db_session)
    await _link(db_session, owner, "uni-code", url="https://example.com/caf\u00e9?q=1")
    r = await client.get("/uni-code", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "https://example.com/caf%C3%A9?q=1"


async def test_db_session_released_before_background_click(
    client, db_session, monkeypatch
):
    """The request's session must be finished before record_click runs, so the
    pooled connection is not held idle-in-transaction through analytics."""
    from app.core.db import get_session

    state = {"released": False}
    seen = []

    async def _tracked_session():
        try:
            yield db_session
        finally:
            state["released"] = True

    async def _spy(data):
        seen.append(state["released"])

    client.app.dependency_overrides[get_session] = _tracked_session
    monkeypatch.setattr(analytics_public, "record_click", _spy)
    owner = await _user(db_session)
    await _link(db_session, owner, "rel-code")
    r = await client.get("/rel-code", follow_redirects=False)
    assert r.status_code == 302
    assert seen == [True]
