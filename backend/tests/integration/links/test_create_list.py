"""Task 7: create, get, list/search, alias availability, links.public."""

import asyncio
import base64
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import text

from app.core.errors import NotFound
from app.modules.links import public
from app.modules.links import service as links_service

from .conftest import register_and_login

LINKS = "/api/v1/links"


async def _create(client, **body):
    body.setdefault("destination_url", "https://example.com/page")
    return await client.post(LINKS, json=body)


async def _scalar(db_session, sql, params=None):
    return (await db_session.execute(text(sql), params or {})).scalar_one()


async def test_create_with_random_code_returns_201_and_version_1_history(
    user_client, db_session
):
    r = await _create(user_client, title="Home")
    assert r.status_code == 201
    j = r.json()
    assert len(j["code"]) == 7 and j["is_custom_alias"] is False
    assert j["short_url"] == f"http://localhost:8080/{j['code']}"
    assert j["status"] == "active" and j["destination_version"] == 1
    assert j["title"] == "Home" and j["deleted_at"] is None
    row = (
        await db_session.execute(
            text(
                "SELECT d.version, d.url, d.changed_by, l.owner_id FROM link_destinations d "
                "JOIN links l ON l.id = d.link_id WHERE l.id = :i"
            ),
            {"i": j["id"]},
        )
    ).one()
    assert row.version == 1 and row.url == "https://example.com/page"
    assert row.changed_by == row.owner_id
    assert (
        await _scalar(
            db_session, "SELECT count(*) FROM short_codes WHERE code=:c", {"c": j["code"]}
        )
        == 1
    )


async def test_short_url_uses_https_when_cookie_secure(user_client, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "COOKIE_SECURE", True)
    j = (await _create(user_client)).json()
    assert j["short_url"].startswith("https://")


async def test_create_with_alias_stores_lowercase(user_client):
    r = await _create(user_client, alias="Spring-Sale")
    assert r.status_code == 201
    assert r.json()["code"] == "spring-sale" and r.json()["is_custom_alias"] is True


async def test_create_invalid_alias_and_destination_return_422(user_client):
    r = await _create(user_client, alias="api")
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "alias"
    r = await _create(user_client, destination_url="ftp://x.io/")
    assert r.status_code == 422
    assert r.json()["errors"][0]["field"] == "destination_url"


async def test_create_with_taken_alias_returns_409_alias_taken(user_client):
    assert (await _create(user_client, alias="promo-1")).status_code == 201
    r = await _create(user_client, alias="PROMO-1")
    assert r.status_code == 409 and r.json()["code"] == "alias_taken"


async def test_create_with_retired_alias_returns_409(user_client, db_session):
    await db_session.execute(
        text("INSERT INTO short_codes (code, retired_at) VALUES ('old-promo', now())")
    )
    r = await _create(user_client, alias="old-promo")
    assert r.status_code == 409 and r.json()["code"] == "alias_taken"


async def test_code_collision_retries_then_succeeds(user_client, monkeypatch):
    first = (await _create(user_client)).json()["code"]
    fresh = "zzzzzzz" if first != "zzzzzzz" else "yyyyyyy"
    seq = iter([first, first, fresh])
    monkeypatch.setattr(links_service, "generate_code", lambda: next(seq))
    r = await _create(user_client)
    assert r.status_code == 201 and r.json()["code"] == fresh


async def test_code_collision_exhausted_returns_500_and_leaves_no_rows(
    user_client, db_session, monkeypatch
):
    first = (await _create(user_client)).json()["code"]
    monkeypatch.setattr(links_service, "generate_code", lambda: first)
    r = await _create(user_client)
    assert r.status_code == 500
    assert await _scalar(db_session, "SELECT count(*) FROM links") == 1


async def test_create_rate_limit_101st_per_hour_returns_429(
    user_client, db_session, insert_link
):
    for i in range(100):
        await insert_link("owner@x.io", f"seed{i:03d}")
    r = await _create(user_client)
    assert r.status_code == 429 and r.headers["retry-after"].isdigit()
    # Links older than the window stop counting.
    await db_session.execute(
        text("UPDATE links SET created_at = now() - interval '2 hours' WHERE code = 'seed000'")
    )
    assert (await _create(user_client)).status_code == 201


async def test_get_own_link_returns_200(user_client, insert_link):
    lid = await insert_link("owner@x.io", "mine123", title="T", disabled=True)
    r = await user_client.get(f"{LINKS}/{lid}")
    assert r.status_code == 200
    assert r.json()["id"] == lid and r.json()["status"] == "disabled"


async def test_get_other_users_link_returns_404(client, insert_link):
    await register_and_login(client, "a@x.io")
    lid = await insert_link("a@x.io", "abcdefg")
    assert (await client.get(f"{LINKS}/{lid}")).status_code == 200
    await register_and_login(client, "b@x.io")  # session switches to b
    r = await client.get(f"{LINKS}/{lid}")
    assert r.status_code == 404 and r.json()["code"] == "link_not_found"


async def test_get_malformed_uuid_returns_404_not_422(user_client):
    assert (await user_client.get(f"{LINKS}/not-a-uuid")).status_code == 404
    assert (await user_client.get(f"{LINKS}/{uuid.uuid4()}")).status_code == 404


async def test_endpoints_require_login(client):
    assert (await client.get(LINKS)).status_code == 401
    assert (await _create(client)).status_code == 401
    assert (await client.get("/api/v1/aliases/foo-bar/availability")).status_code == 401


async def test_list_paginates_with_stable_cursor_and_limit_bounds(
    user_client, insert_link
):
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for i in range(25):
        # Pairs share a timestamp, so the id tiebreaker is exercised.
        await insert_link(
            "owner@x.io", f"code{i:03d}", created_at=base + timedelta(minutes=i // 2)
        )
    p1 = (await user_client.get(LINKS)).json()
    assert len(p1["items"]) == 20 and p1["next_cursor"]
    p2 = (await user_client.get(LINKS, params={"cursor": p1["next_cursor"]})).json()
    assert len(p2["items"]) == 5 and p2["next_cursor"] is None
    items = p1["items"] + p2["items"]
    assert len({i["id"] for i in items}) == 25
    keys = [(i["created_at"], i["id"]) for i in items]
    assert keys == sorted(keys, reverse=True)
    assert (await user_client.get(LINKS, params={"limit": 101})).status_code == 422
    assert (await user_client.get(LINKS, params={"limit": 0})).status_code == 422
    assert (await user_client.get(LINKS, params={"cursor": "garbage"})).status_code == 422
    assert len((await user_client.get(LINKS, params={"limit": 5})).json()["items"]) == 5


async def test_list_only_returns_own_links(client, insert_link):
    await register_and_login(client, "a@x.io")
    await register_and_login(client, "b@x.io")  # session is now b
    await insert_link("a@x.io", "alinkxx")
    await insert_link("b@x.io", "blinkxx")
    items = (await client.get(LINKS)).json()["items"]
    assert [i["code"] for i in items] == ["blinkxx"]


async def test_list_filters_deleted_and_searches_q(user_client, insert_link):
    await insert_link("owner@x.io", "live001", title="Spring Sale")
    await insert_link("owner@x.io", "off0001", disabled=True)
    await insert_link("owner@x.io", "gone001", deleted=True, title="Old")
    await insert_link("owner@x.io", "pct0001", title="50% off_deal", url="https://shop.io/x")
    await insert_link("owner@x.io", "dest001", url="https://example.com/Winter")

    active = {i["code"] for i in (await user_client.get(LINKS)).json()["items"]}
    assert active == {"live001", "off0001", "pct0001", "dest001"}  # disabled included
    deleted = (await user_client.get(LINKS, params={"status": "deleted"})).json()["items"]
    assert [i["code"] for i in deleted] == ["gone001"]
    assert deleted[0]["status"] == "deleted"

    async def q(term, **kw):
        r = await user_client.get(LINKS, params={"q": term, **kw})
        return {i["code"] for i in r.json()["items"]}

    assert await q("spring") == {"live001"}  # title, case-insensitive
    assert await q("LIVE0") == {"live001"}  # code
    assert await q("winter") == {"dest001"}  # destination
    assert await q("50%") == {"pct0001"}  # % is literal, not a wildcard
    assert await q("%") == {"pct0001"}
    assert await q("_deal") == {"pct0001"}
    assert await q("_") == {"pct0001"}  # only row with a literal underscore
    assert await q("old", status="deleted") == {"gone001"}
    assert (await user_client.get(LINKS, params={"status": "bogus"})).status_code == 422


async def test_alias_availability_reports_taken_reserved_invalid(user_client, db_session):
    await _create(user_client, alias="taken-one")
    await db_session.execute(
        text("INSERT INTO short_codes (code, retired_at) VALUES ('retired-one', now())")
    )

    async def check(alias):
        r = await user_client.get(f"/api/v1/aliases/{alias}/availability")
        assert r.status_code == 200
        return r.json()

    assert await check("free-name") == {"available": True, "reason": None}
    assert await check("Taken-One") == {"available": False, "reason": "taken"}
    assert await check("retired-one") == {"available": False, "reason": "taken"}
    assert await check("admin") == {"available": False, "reason": "reserved"}
    assert await check("a") == {"available": False, "reason": "invalid_format"}
    assert await check("-bad-") == {"available": False, "reason": "invalid_format"}


async def test_alias_availability_rate_limited_61st_per_minute(user_client, monkeypatch):
    # Freeze the limiter's clock so a minute rollover mid-test cannot reset the bucket.
    monkeypatch.setattr(links_service, "time", SimpleNamespace(time=lambda: 1_000_000.0))
    for _ in range(60):
        r = await user_client.get("/api/v1/aliases/free-name/availability")
        assert r.status_code == 200
    r = await user_client.get("/api/v1/aliases/free-name/availability")
    assert r.status_code == 429 and r.headers["retry-after"].isdigit()


async def test_alias_availability_counter_is_bounded(user_client):
    uid = uuid.uuid4()
    for bucket in range(1000, 1010):
        links_service._alias_hits[(uid, bucket)] = 1
    await user_client.get("/api/v1/aliases/free-name/availability")
    assert len(links_service._alias_hits) <= 3


async def test_public_get_owned_link_and_owned_link_ids(client, db_session, insert_link):
    await register_and_login(client, "a@x.io")
    await register_and_login(client, "b@x.io")
    la = uuid.UUID(await insert_link("a@x.io", "pubaaaa"))
    lb = uuid.UUID(await insert_link("b@x.io", "pubbbbb", deleted=True))
    ua = await _scalar(db_session, "SELECT id FROM users WHERE email='a@x.io'")
    ub = await _scalar(db_session, "SELECT id FROM users WHERE email='b@x.io'")

    ref = await public.get_owned_link(db_session, ua, la)
    assert (ref.id, ref.code, ref.deleted_at, ref.disabled_at) == (la, "pubaaaa", None, None)
    assert (await public.get_owned_link(db_session, ub, lb)).deleted_at is not None
    with pytest.raises(NotFound):
        await public.get_owned_link(db_session, ua, lb)
    assert await public.owned_link_ids(db_session, ua, [la, lb, uuid.uuid4()]) == {la}
    assert await public.owned_link_ids(db_session, ua, []) == set()


@pytest.mark.committed
async def test_concurrent_same_alias_one_201_one_409(committed_client):
    await register_and_login(committed_client, "race@x.io")
    results = await asyncio.gather(
        *(_create(committed_client, alias="race-alias") for _ in range(2))
    )
    assert sorted(r.status_code for r in results) == [201, 409]


@pytest.mark.committed
async def test_concurrent_same_alias_different_users_one_201_one_409(committed_client):
    """Different users take different advisory locks, so the race reaches ON CONFLICT."""
    second = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=committed_client.app),
        base_url="http://testserver",
        headers=dict(committed_client.headers),
    )
    async with second:
        await register_and_login(committed_client, "r1@x.io")
        await register_and_login(second, "r2@x.io")
        results = await asyncio.gather(
            _create(committed_client, alias="cross-race"),
            _create(second, alias="cross-race"),
        )
    assert sorted(r.status_code for r in results) == [201, 409]


@pytest.mark.parametrize(
    "raw",
    [
        "0001-01-01T00:00:00+14:00",  # UTC conversion underflows -> OverflowError
        "9999-12-31T23:59:59-14:00",  # UTC conversion overflows -> OverflowError
        "2026-01-01T00:00:00",  # naive timestamp is never issued by us
    ],
)
async def test_forged_extreme_cursor_returns_422_not_500(user_client, raw):
    cursor = base64.urlsafe_b64encode(f"{raw}|{uuid.uuid4()}".encode()).decode()
    r = await user_client.get(LINKS, params={"cursor": cursor})
    assert r.status_code == 422 and r.json()["code"] == "invalid_cursor"
