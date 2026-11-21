"""Task 8: edit destination, history, delete/restore, links.public additions."""

import asyncio
import uuid

import pytest
from sqlalchemy import text

from app.modules.links import public

from .conftest import register_and_login

LINKS = "/api/v1/links"


async def _create(client, url="https://example.com/one", **body):
    r = await client.post(LINKS, json={"destination_url": url, **body})
    assert r.status_code == 201
    return r.json()


async def _scalar(db_session, sql, params=None):
    return (await db_session.execute(text(sql), params or {})).scalar_one()


async def test_edit_destination_increments_version_and_keeps_code(user_client):
    link = await _create(user_client)
    r = await user_client.patch(
        f"{LINKS}/{link['id']}", json={"destination_url": "https://Example.com/two"}
    )
    assert r.status_code == 200
    j = r.json()
    assert j["code"] == link["code"] and j["destination_version"] == 2
    assert j["destination_url"] == "https://example.com/two"  # normalized like create
    assert j["updated_at"] >= link["updated_at"]


async def test_history_shows_previous_and_new_url_and_editor(user_client, db_session):
    link = await _create(user_client)
    await user_client.patch(
        f"{LINKS}/{link['id']}", json={"destination_url": "https://example.com/two"}
    )
    await user_client.patch(
        f"{LINKS}/{link['id']}", json={"destination_url": "https://example.com/three"}
    )
    r = await user_client.get(f"{LINKS}/{link['id']}/history")
    assert r.status_code == 200
    items = r.json()["items"]
    assert [i["version"] for i in items] == [3, 2, 1]  # newest first
    assert [i["url"] for i in items] == [
        "https://example.com/three",
        "https://example.com/two",
        "https://example.com/one",
    ]
    assert [i["previous_url"] for i in items] == [
        "https://example.com/two",
        "https://example.com/one",
        None,
    ]
    uid = str(await _scalar(db_session, "SELECT id FROM users WHERE email='owner@x.io'"))
    assert all(i["changed_by"] == uid and i["created_at"] for i in items)


async def test_history_of_other_users_link_returns_404(client, insert_link):
    await register_and_login(client, "a@x.io")
    lid = await insert_link("a@x.io", "hista01")
    await register_and_login(client, "b@x.io")
    assert (await client.get(f"{LINKS}/{lid}/history")).status_code == 404
    assert (await client.get(f"{LINKS}/nope/history")).status_code == 404


async def test_edit_validates_new_url_same_rules(user_client):
    link = await _create(user_client)
    r = await user_client.patch(
        f"{LINKS}/{link['id']}", json={"destination_url": "javascript:alert(1)"}
    )
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "destination_url"
    assert (await user_client.get(f"{LINKS}/{link['id']}")).json()["destination_version"] == 1


async def test_edit_rejects_code_alias_and_empty_body(user_client):
    link = await _create(user_client)
    for body, field in (({"code": "x"}, "code"), ({"alias": "x"}, "alias")):
        r = await user_client.patch(f"{LINKS}/{link['id']}", json=body)
        assert r.status_code == 422 and r.json()["errors"][0]["field"] == field
    assert (await user_client.patch(f"{LINKS}/{link['id']}", json={})).status_code == 422


async def test_edit_title_only_does_not_create_version(user_client, db_session):
    link = await _create(user_client)
    r = await user_client.patch(f"{LINKS}/{link['id']}", json={"title": "New title"})
    assert r.status_code == 200
    assert r.json()["title"] == "New title" and r.json()["destination_version"] == 1
    assert await _scalar(db_session, "SELECT count(*) FROM link_destinations") == 1
    # Same URL as current: no new version either.
    r = await user_client.patch(
        f"{LINKS}/{link['id']}", json={"destination_url": link["destination_url"]}
    )
    assert r.status_code == 200 and r.json()["destination_version"] == 1
    assert await _scalar(db_session, "SELECT count(*) FROM link_destinations") == 1


async def test_edit_disabled_link_returns_403_link_disabled(user_client, insert_link):
    lid = await insert_link("owner@x.io", "disab01", disabled=True)
    r = await user_client.patch(f"{LINKS}/{lid}", json={"title": "x"})
    assert r.status_code == 403 and r.json()["code"] == "link_disabled"


async def test_edit_deleted_or_unknown_link_returns_404(client, insert_link):
    await register_and_login(client, "a@x.io")
    gone = await insert_link("a@x.io", "gonea01", deleted=True)
    r = await client.patch(f"{LINKS}/{gone}", json={"title": "x"})
    assert r.status_code == 404 and r.json()["code"] == "link_not_found"
    r = await client.patch(f"{LINKS}/{uuid.uuid4()}", json={"title": "x"})
    assert r.status_code == 404
    assert (await client.patch(f"{LINKS}/garbage", json={"title": "x"})).status_code == 404


async def test_edit_foreign_link_returns_404_and_changes_nothing(
    client, insert_link, db_session
):
    await register_and_login(client, "a@x.io")
    mine = await insert_link("a@x.io", "minea01")
    await register_and_login(client, "b@x.io")
    body = {"title": "hijack", "destination_url": "https://evil.example.com/"}
    r = await client.patch(f"{LINKS}/{mine}", json=body)
    assert r.status_code == 404 and r.json()["code"] == "link_not_found"
    row = (
        await db_session.execute(
            text("SELECT title, destination_url, destination_version FROM links WHERE id=:i"),
            {"i": mine},
        )
    ).one()
    assert tuple(row) == (None, "https://example.com/p", 1)  # row exists, untouched


async def _seed_60_edits(user_client, db_session):
    """A link whose owner already made 60 edits (versions 2..61) in the last hour."""
    link = await _create(user_client)
    await db_session.execute(
        text(
            "INSERT INTO link_destinations (link_id, version, url, changed_by) "
            "SELECT :l, v, 'https://example.com/v' || v, u.id "
            "FROM generate_series(2, 61) v, users u WHERE u.email='owner@x.io'"
        ),
        {"l": link["id"]},
    )
    await db_session.execute(
        text("UPDATE links SET destination_version = 61 WHERE id = :l"), {"l": link["id"]}
    )
    await db_session.commit()  # keep seeds across a service rollback() on the 429 path
    return link


NEW_URL = {"destination_url": "https://example.com/new"}


async def test_edit_rate_limit_61st_per_hour_returns_429(user_client, db_session):
    link = await _seed_60_edits(user_client, db_session)
    r = await user_client.patch(f"{LINKS}/{link['id']}", json=NEW_URL)
    assert r.status_code == 429 and r.headers["retry-after"].isdigit()
    # Title-only edits are not destination edits: allowed at the limit.
    r = await user_client.patch(f"{LINKS}/{link['id']}", json={"title": "ok"})
    assert r.status_code == 200
    # Once one edit leaves the window, a destination edit goes through.
    await db_session.execute(
        text("UPDATE link_destinations SET created_at = now() - interval '2 hours' WHERE version = 2")
    )
    r = await user_client.patch(f"{LINKS}/{link['id']}", json=NEW_URL)
    assert r.status_code == 200 and r.json()["destination_version"] == 62


async def test_delete_then_restore_within_30_days(user_client):
    link = await _create(user_client)
    assert (await user_client.delete(f"{LINKS}/{link['id']}")).status_code == 204
    r = await user_client.get(f"{LINKS}/{link['id']}")
    assert r.json()["status"] == "deleted" and r.json()["deleted_at"]
    listed = (await user_client.get(LINKS)).json()["items"]
    assert link["id"] not in [i["id"] for i in listed]
    # History stays readable for deleted links.
    assert (await user_client.get(f"{LINKS}/{link['id']}/history")).status_code == 200
    r = await user_client.post(f"{LINKS}/{link['id']}/restore")
    assert r.status_code == 200
    assert r.json()["status"] == "active" and r.json()["deleted_at"] is None


async def test_delete_is_idempotent_and_keeps_first_deleted_at(user_client, db_session):
    link = await _create(user_client)
    sql = "SELECT deleted_at FROM links WHERE id=:i"
    assert (await user_client.delete(f"{LINKS}/{link['id']}")).status_code == 204
    first = await _scalar(db_session, sql, {"i": link["id"]})
    assert (await user_client.delete(f"{LINKS}/{link['id']}")).status_code == 204
    assert first == await _scalar(db_session, sql, {"i": link["id"]})


async def test_delete_unknown_or_malformed_returns_404(user_client):
    assert (await user_client.delete(f"{LINKS}/{uuid.uuid4()}")).status_code == 404
    assert (await user_client.delete(f"{LINKS}/garbage")).status_code == 404
    assert (await user_client.post(f"{LINKS}/garbage/restore")).status_code == 404


async def test_delete_foreign_link_returns_404_and_keeps_it_active(
    client, insert_link, db_session
):
    await register_and_login(client, "a@x.io")
    lid = await insert_link("a@x.io", "dela001")
    await register_and_login(client, "b@x.io")
    assert (await client.delete(f"{LINKS}/{lid}")).status_code == 404
    deleted_at = await _scalar(db_session, "SELECT deleted_at FROM links WHERE id=:i", {"i": lid})
    assert deleted_at is None


async def test_restore_foreign_deleted_link_returns_404_and_stays_deleted(
    client, insert_link, db_session
):
    await register_and_login(client, "a@x.io")
    lid = await insert_link("a@x.io", "resa001", deleted=True)
    await register_and_login(client, "b@x.io")
    assert (await client.post(f"{LINKS}/{lid}/restore")).status_code == 404
    deleted_at = await _scalar(db_session, "SELECT deleted_at FROM links WHERE id=:i", {"i": lid})
    assert deleted_at is not None


async def test_restore_not_deleted_returns_404(user_client):
    link = await _create(user_client)
    r = await user_client.post(f"{LINKS}/{link['id']}/restore")
    assert r.status_code == 404 and r.json()["code"] == "link_not_found"


async def test_restore_after_30_days_returns_404(user_client, db_session):
    link = await _create(user_client)
    await user_client.delete(f"{LINKS}/{link['id']}")
    await db_session.execute(
        text("UPDATE links SET deleted_at = now() - interval '31 days' WHERE id=:i"),
        {"i": link["id"]},
    )
    assert (await user_client.post(f"{LINKS}/{link['id']}/restore")).status_code == 404
    await db_session.execute(
        text("UPDATE links SET deleted_at = now() - interval '29 days' WHERE id=:i"),
        {"i": link["id"]},
    )
    assert (await user_client.post(f"{LINKS}/{link['id']}/restore")).status_code == 200


async def test_delete_disabled_link_is_allowed(user_client, insert_link):
    lid = await insert_link("owner@x.io", "disab02", disabled=True)
    assert (await user_client.delete(f"{LINKS}/{lid}")).status_code == 204
    # Status precedence: still reported disabled; restore keeps the disable.
    r = await user_client.post(f"{LINKS}/{lid}/restore")
    assert r.status_code == 200 and r.json()["status"] == "disabled"


async def test_public_history_set_disabled_and_get_link_by_code(user_client, db_session):
    link = await _create(user_client)
    await user_client.patch(
        f"{LINKS}/{link['id']}", json={"destination_url": "https://example.com/two"}
    )
    lid = uuid.UUID(link["id"])

    versions = await public.history(db_session, lid)
    assert [(v.version, v.url, v.previous_url) for v in versions] == [
        (2, "https://example.com/two", "https://example.com/one"),
        (1, "https://example.com/one", None),
    ]

    view = await public.get_link_by_code(db_session, link["code"])
    assert view is not None and view.id == lid and view.status == "active"
    assert view.destination_url == "https://example.com/two"
    assert view.destination_version == 2
    owner = await _scalar(db_session, "SELECT id FROM users WHERE email='owner@x.io'")
    assert view.owner_id == owner
    assert await public.get_link_by_code(db_session, "nonexist") is None

    await public.set_disabled(db_session, lid, True)
    assert (await public.get_link_by_code(db_session, link["code"])).status == "disabled"
    assert (await user_client.get(f"{LINKS}/{link['id']}")).json()["status"] == "disabled"
    await public.set_disabled(db_session, lid, False)
    assert (await public.get_link_by_code(db_session, link["code"])).status == "active"
    await user_client.delete(f"{LINKS}/{link['id']}")
    assert (await public.get_link_by_code(db_session, link["code"])).status == "deleted"


@pytest.mark.committed
async def test_concurrent_edits_produce_distinct_versions(committed_client):
    await register_and_login(committed_client, "race@x.io")
    link = await _create(committed_client)
    results = await asyncio.gather(
        *(
            committed_client.patch(
                f"{LINKS}/{link['id']}",
                json={"destination_url": f"https://example.com/p{i}"},
            )
            for i in range(2)
        )
    )
    assert [r.status_code for r in results] == [200, 200]
    assert sorted(r.json()["destination_version"] for r in results) == [2, 3]


async def test_set_disabled_is_idempotent_and_reports_unknown_ids(user_client, db_session):
    """Re-disabling keeps the first disabled_at; an unknown id returns False."""
    import uuid

    from sqlalchemy import text

    from app.modules.links import public

    created = await user_client.post(
        "/api/v1/links", json={"destination_url": "https://example.com/x"}
    )
    lid = uuid.UUID(created.json()["id"])

    async def _disabled_at():
        row = await db_session.execute(
            text("SELECT disabled_at FROM links WHERE id = :i"), {"i": lid}
        )
        return row.scalar_one()

    assert await public.set_disabled(db_session, lid, True) is True
    first = await _disabled_at()
    assert first is not None
    # Move the clock: now() is the txn start, so use clock_timestamp via a manual bump.
    await db_session.execute(
        text("UPDATE links SET disabled_at = disabled_at - interval '1 hour' WHERE id=:i"),
        {"i": lid},
    )
    bumped = await _disabled_at()
    assert await public.set_disabled(db_session, lid, True) is True
    assert await _disabled_at() == bumped  # not overwritten with a new now()
    assert await public.set_disabled(db_session, lid, False) is True
    assert await _disabled_at() is None
    assert await public.set_disabled(db_session, uuid.uuid4(), True) is False
