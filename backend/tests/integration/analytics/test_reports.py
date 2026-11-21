"""Analytics reporting endpoints (spec 8.1, 17): per-link report + dashboard summaries.

Clicks are seeded straight into ``clicks``. Click times sit at noon UTC on a
given day offset so day bucketing is unambiguous.
"""

import uuid
from datetime import datetime, time, timedelta, timezone

import pytest
from sqlalchemy import text

from tests.integration.links.conftest import register_and_login

UTC = timezone.utc


# Frozen clock: the service's notion of "today" is pinned, so seeding relative to
# today() can never straddle a UTC midnight between seeding and the request.
FROZEN_NOW = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)  # deliberately not the real date


def today() -> datetime:
    return FROZEN_NOW


@pytest.fixture(autouse=True)
def _frozen_clock(monkeypatch):
    from app.modules.analytics import service

    monkeypatch.setattr(service, "_today", lambda: FROZEN_NOW.date())


def at(days_ago: int, hour: int = 12, minute: int = 0) -> datetime:
    d = today().date() - timedelta(days=days_ago)
    return datetime.combine(d, time(hour, minute), tzinfo=UTC)


async def make_user(session, email: str) -> None:
    await session.execute(
        text("INSERT INTO users (name, email, password_hash) VALUES ('Bo', :e, 'x')"),
        {"e": email},
    )
    await session.commit()


async def make_link(session, owner_email: str, code: str, *, deleted: bool = False) -> uuid.UUID:
    await session.execute(text("INSERT INTO short_codes (code) VALUES (:c)"), {"c": code})
    row = await session.execute(
        text(
            "INSERT INTO links (owner_id, code, is_custom_alias, destination_url, deleted_at) "
            "SELECT id, :c, false, 'https://example.com/p', CASE WHEN :d THEN now() END "
            "FROM users WHERE email = :e RETURNING id"
        ),
        {"c": code, "e": owner_email, "d": deleted},
    )
    link_id = row.scalar_one()
    await session.commit()  # release savepoint; outer test txn still rolls back
    return link_id


async def add_click(
    session,
    link_id,
    when: datetime,
    *,
    country="US",
    device="desktop",
    browser="Chrome",
    os="Windows",
    referrer=None,
    bot=False,
    version=1,
    n=1,
) -> None:
    for _ in range(n):
        await session.execute(
            text(
                "INSERT INTO clicks (link_id, destination_version, clicked_at, country, "
                "device_type, browser, os, referrer_host, is_bot) "
                "VALUES (:l, :v, :t, :c, :d, :b, :o, :r, :bot)"
            ),
            {
                "l": link_id, "v": version, "t": when, "c": country, "d": device,
                "b": browser, "o": os, "r": referrer, "bot": bot,
            },
        )
    await session.commit()


@pytest.fixture
async def user_client(client):
    await register_and_login(client, "owner@x.io")
    return client


@pytest.fixture
async def link(user_client, db_session):
    class L:
        pass

    L.id = await make_link(db_session, "owner@x.io", "spring-sale")
    return L


def url(link_id, **params) -> str:
    qs = "&".join(f"{k}={v}" for k, v in params.items())
    return f"/api/v1/links/{link_id}/analytics" + (f"?{qs}" if qs else "")


async def test_link_with_no_clicks_returns_zero_filled_series_and_empty_breakdowns(
    user_client, link
):
    r = await user_client.get(url(link.id, range="7d"))
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 0 and len(body["daily"]) == 7
    assert all(d["clicks"] == 0 for d in body["daily"])
    assert body["daily"][-1]["day"] == today().date().isoformat()
    assert body["daily"][0]["day"] == (today().date() - timedelta(days=6)).isoformat()
    for key in ("countries", "devices", "browsers", "os", "referrers", "versions"):
        assert body[key] == []


@pytest.mark.parametrize("rng,days", [("7d", 7), ("30d", 30), ("90d", 90), ("12m", 365)])
async def test_range_sets_series_length(user_client, link, rng, days):
    body = (await user_client.get(url(link.id, range=rng))).json()
    assert len(body["daily"]) == days
    days_list = [d["day"] for d in body["daily"]]
    assert days_list == sorted(days_list) and len(set(days_list)) == days


async def test_default_range_is_30_days(user_client, link):
    assert len((await user_client.get(url(link.id))).json()["daily"]) == 30


async def test_clicks_are_bucketed_by_utc_day_and_range_bounded(user_client, link, db_session):
    await add_click(db_session, link.id, at(0), n=2)
    await add_click(db_session, link.id, at(1, 23, 59), n=1)  # late evening UTC
    await add_click(db_session, link.id, at(2, 0, 0), n=1)  # exactly midnight UTC
    await add_click(db_session, link.id, at(7), n=5)  # outside 7d (8th day back)
    body = (await user_client.get(url(link.id, range="7d"))).json()
    by_day = {d["day"]: d["clicks"] for d in body["daily"]}
    assert by_day[at(0).date().isoformat()] == 2
    assert by_day[at(1).date().isoformat()] == 1
    assert by_day[at(2).date().isoformat()] == 1
    assert body["total"] == 4 == sum(by_day.values())
    wide = (await user_client.get(url(link.id, range="30d"))).json()
    assert wide["total"] == 9


async def test_bots_excluded_by_default_included_with_flag(user_client, link, db_session):
    await add_click(db_session, link.id, at(0), n=3, country="DE", browser="Chrome")
    await add_click(
        db_session, link.id, at(0), n=4, bot=True, country="FR", browser="Slackbot",
        device="bot", referrer="bot.example", version=2,
    )
    default = (await user_client.get(url(link.id, range="7d"))).json()
    assert default["total"] == 3
    assert [c["value"] for c in default["countries"]] == ["DE"]
    assert [b["value"] for b in default["browsers"]] == ["Chrome"]
    assert default["referrers"] == [{"value": None, "clicks": 3}]
    assert default["versions"] == [{"version": 1, "clicks": 3}]
    assert sum(d["clicks"] for d in default["daily"]) == 3
    with_bots = (await user_client.get(url(link.id, range="7d", include_bots="true"))).json()
    assert with_bots["total"] == 7
    assert {c["value"]: c["clicks"] for c in with_bots["countries"]} == {"DE": 3, "FR": 4}
    assert with_bots["versions"] == [{"version": 1, "clicks": 3}, {"version": 2, "clicks": 4}]


async def test_breakdowns_top_10_ordered_desc(user_client, link, db_session):
    for i in range(12):  # AA..AL with 12..1 clicks
        await add_click(db_session, link.id, at(0), n=12 - i, country=f"A{chr(65 + i)}")
    await add_click(db_session, link.id, at(1), n=5, country=None, referrer="t.co")
    body = (await user_client.get(url(link.id, range="7d"))).json()
    countries = body["countries"]
    assert len(countries) == 10
    counts = [c["clicks"] for c in countries]
    assert counts == sorted(counts, reverse=True)
    assert countries[0] == {"value": "AA", "clicks": 12}
    assert {"value": None, "clicks": 5} in countries  # unknown country is reportable
    assert "AL" not in [c["value"] for c in countries]  # smallest cut
    assert body["referrers"][0] == {"value": None, "clicks": 78}
    assert body["referrers"][1] == {"value": "t.co", "clicks": 5}


async def test_breakdown_ties_are_broken_by_value_with_null_last(user_client, link, db_session):
    for c in ("ZA", "BR", None, "CA"):
        await add_click(db_session, link.id, at(0), n=2, country=c)
    body = (await user_client.get(url(link.id, range="7d"))).json()
    assert [c["value"] for c in body["countries"]] == ["BR", "CA", "ZA", None]


async def test_breakdown_tie_at_rank_10_cut_matches_displayed_order(
    user_client, link, db_session
):
    """11 browsers tied: the top-10 cut uses the same (code point) order as the display.

    Under a linguistic collation (en_US) "Zed" sorts after "a0".."a9" and would be cut;
    in code point order (COLLATE "C", and Python's str order) "Zed" comes first.
    """
    values = ["Zed"] + [f"a{i}" for i in range(10)]
    for v in values:
        await add_click(db_session, link.id, at(0), n=1, browser=v)
    body = (await user_client.get(url(link.id, range="7d"))).json()
    assert [b["value"] for b in body["browsers"]] == sorted(values)[:10]


async def test_all_breakdown_dimensions_populated(user_client, link, db_session):
    await add_click(
        db_session, link.id, at(0), n=2, device="mobile", browser="Mobile Safari",
        os="iOS", referrer="news.example", country="GB",
    )
    body = (await user_client.get(url(link.id, range="7d"))).json()
    assert body["devices"] == [{"value": "mobile", "clicks": 2}]
    assert body["browsers"] == [{"value": "Mobile Safari", "clicks": 2}]
    assert body["os"] == [{"value": "iOS", "clicks": 2}]
    assert body["referrers"] == [{"value": "news.example", "clicks": 2}]
    assert body["countries"] == [{"value": "GB", "clicks": 2}]


async def test_versions_split_after_destination_edit(user_client, link, db_session):
    await add_click(db_session, link.id, at(3), n=4, version=1)
    await add_click(db_session, link.id, at(0), n=6, version=2)
    await add_click(db_session, link.id, at(0), n=1, version=10)
    body = (await user_client.get(url(link.id, range="7d"))).json()
    assert body["versions"] == [
        {"version": 1, "clicks": 4},
        {"version": 2, "clicks": 6},
        {"version": 10, "clicks": 1},  # numeric, not lexical, order
    ]


async def test_clicks_of_other_links_are_not_counted(user_client, link, db_session):
    other = await make_link(db_session, "owner@x.io", "other-link")
    await add_click(db_session, other, at(0), n=9)
    await add_click(db_session, link.id, at(0), n=1)
    assert (await user_client.get(url(link.id, range="7d"))).json()["total"] == 1


@pytest.mark.parametrize(
    "qs", ["range=1d", "range=", "range=7D", "range=14d", "include_bots=maybe"]
)
async def test_invalid_query_returns_422(user_client, link, qs):
    r = await user_client.get(f"/api/v1/links/{link.id}/analytics?{qs}")
    assert r.status_code == 422


async def test_other_users_link_analytics_returns_404(client, db_session):
    await make_user(db_session, "owner@x.io")
    victim = await make_link(db_session, "owner@x.io", "victim-link")
    await register_and_login(client, "intruder@x.io")
    r = await client.get(url(victim, range="7d"))
    assert r.status_code == 404


async def test_unknown_and_malformed_link_ids_return_404(user_client):
    assert (await user_client.get(url(uuid.uuid4()))).status_code == 404
    assert (await user_client.get(url("not-a-uuid"))).status_code == 404


async def test_analytics_requires_login(client):
    r = await client.get(url(uuid.uuid4()))
    assert r.status_code == 401


async def test_deleted_link_analytics_still_readable(user_client, db_session):
    gone = await make_link(db_session, "owner@x.io", "gone-link", deleted=True)
    await add_click(db_session, gone, at(0), n=3)
    r = await user_client.get(url(gone, range="7d"))
    assert r.status_code == 200 and r.json()["total"] == 3


# ---- link-summaries ----------------------------------------------------------------


def summaries(ids) -> str:
    return "/api/v1/analytics/link-summaries?link_ids=" + ",".join(str(i) for i in ids)


async def test_link_summaries_counts_30d_excluding_bots(user_client, link, db_session):
    quiet = await make_link(db_session, "owner@x.io", "quiet-link")
    await add_click(db_session, link.id, at(0), n=2)
    await add_click(db_session, link.id, at(29), n=1)  # oldest day inside 30d
    await add_click(db_session, link.id, at(30), n=7)  # outside
    await add_click(db_session, link.id, at(0), n=5, bot=True)
    r = await user_client.get(summaries([link.id, quiet]))
    assert r.status_code == 200
    items = {i["link_id"]: i["clicks_30d"] for i in r.json()["items"]}
    assert items == {str(link.id): 3, str(quiet): 0}


async def test_link_summaries_omits_unowned_ids_and_caps_at_100(user_client, link, db_session):
    await make_user(db_session, "other@x.io")
    foreign = await make_link(db_session, "other@x.io", "foreign-link")
    await add_click(db_session, foreign, at(0), n=4)
    r = await user_client.get(summaries([link.id, foreign, uuid.uuid4()]))
    assert [i["link_id"] for i in r.json()["items"]] == [str(link.id)]

    ok = await user_client.get(summaries([uuid.uuid4() for _ in range(100)]))
    assert ok.status_code == 200 and ok.json() == {"items": []}
    too_many = await user_client.get(summaries([uuid.uuid4() for _ in range(101)]))
    assert too_many.status_code == 422


async def test_link_summaries_validation_and_dedupe(user_client, link):
    assert (await user_client.get("/api/v1/analytics/link-summaries")).status_code == 422
    bad = await user_client.get(summaries([link.id]) + ",not-a-uuid")
    assert bad.status_code == 422
    dup = await user_client.get(summaries([link.id, link.id]))
    assert [i["link_id"] for i in dup.json()["items"]] == [str(link.id)]


async def test_link_summaries_includes_deleted_links_and_requires_login(
    user_client, db_session, client
):
    gone = await make_link(db_session, "owner@x.io", "gone-two", deleted=True)
    await add_click(db_session, gone, at(1), n=2)
    items = (await user_client.get(summaries([gone]))).json()["items"]
    assert items == [{"link_id": str(gone), "clicks_30d": 2}]
    client.cookies.clear()
    assert (await client.get(summaries([gone]))).status_code == 401
