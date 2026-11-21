"""0004_analytics creates clicks / click_daily exactly as spec section 7."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError


async def _link(db) -> str:
    owner = (
        await db.execute(
            text("INSERT INTO users (name, email, password_hash) VALUES ('A','s@x.io','x') RETURNING id")
        )
    ).scalar_one()
    await db.execute(text("INSERT INTO short_codes (code) VALUES ('schema-a')"))
    return (
        await db.execute(
            text(
                "INSERT INTO links (owner_id, code, is_custom_alias, destination_url) "
                "VALUES (:o, 'schema-a', false, 'https://e.x') RETURNING id"
            ),
            {"o": owner},
        )
    ).scalar_one()


async def test_indexes_exist(db_session):
    rows = await db_session.execute(
        text("SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'clicks'")
    )
    idx = dict(rows.all())
    assert "(link_id, clicked_at)" in idx["clicks_link_time_idx"]
    assert "USING brin (clicked_at)" in idx["clicks_time_brin"]


@pytest.mark.parametrize(
    "column,value",
    [
        ("country", "au"),
        ("country", "AUS"),
        ("device_type", "phone"),
        ("browser", "x" * 51),
        ("os", "x" * 51),
        ("referrer_host", "x" * 254),
    ],
)
async def test_click_checks_reject_bad_values(db_session, column, value):
    link_id = await _link(db_session)
    vals = {
        "country": "AU",
        "device_type": "desktop",
        "browser": "Chrome",
        "os": "Windows",
        "referrer_host": "a.example",
        column: value,
    }
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            await db_session.execute(
                text(
                    "INSERT INTO clicks (link_id, destination_version, clicked_at, country, "
                    "device_type, browser, os, referrer_host, is_bot) VALUES (:l, 1, now(), "
                    ":country, :device_type, :browser, :os, :referrer_host, false)"
                ),
                {"l": link_id, **vals},
            )


async def test_click_daily_rejects_negative_and_cascades(db_session):
    link_id = await _link(db_session)
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            await db_session.execute(
                text("INSERT INTO click_daily VALUES (:l, current_date, -1, 0)"), {"l": link_id}
            )
    await db_session.execute(
        text("INSERT INTO click_daily VALUES (:l, current_date, 3, 1)"), {"l": link_id}
    )
    await db_session.execute(text("DELETE FROM links WHERE id = :l"), {"l": link_id})
    assert (await db_session.execute(text("SELECT count(*) FROM click_daily"))).scalar_one() == 0


async def test_click_daily_day_index_exists(db_session):
    """0006: serves the maintenance job's max(day) lookup (PK leads with link_id)."""
    rows = await db_session.execute(
        text("SELECT indexdef FROM pg_indexes WHERE indexname = 'click_daily_day_idx'")
    )
    defs = [r[0] for r in rows.all()]
    assert len(defs) == 1
    assert "ON public.click_daily" in defs[0] and "(day)" in defs[0]
