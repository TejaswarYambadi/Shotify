import re

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.modules.links.codes import generate_code


def test_generate_code_is_7_chars_lowercase_alnum():
    assert re.fullmatch(r"[a-z0-9]{7}", generate_code())


def test_generate_code_varies():
    assert len({generate_code() for _ in range(50)}) > 45


@pytest.mark.parametrize("code", ["a", "ab", "-abc", "abc-", "ABC", "a_c", "a" * 51])
async def test_short_codes_check_constraint_rejects_bad_codes(db_session, code):
    with pytest.raises(IntegrityError):
        await db_session.execute(text("INSERT INTO short_codes (code) VALUES (:c)"), {"c": code})


async def test_short_codes_accepts_valid_and_enforces_pk(db_session):
    await db_session.execute(text("INSERT INTO short_codes (code) VALUES ('abc')"))
    with pytest.raises(IntegrityError):
        await db_session.execute(text("INSERT INTO short_codes (code) VALUES ('abc')"))


async def test_link_destinations_unique_link_version(db_session):
    uid = (await db_session.execute(text(
        "INSERT INTO users (name,email,password_hash) VALUES ('n','a@b.co','x') RETURNING id"))).scalar_one()
    await db_session.execute(text("INSERT INTO short_codes (code) VALUES ('abc1234')"))
    lid = (await db_session.execute(text(
        "INSERT INTO links (owner_id, code, is_custom_alias, destination_url) "
        "VALUES (:u,'abc1234',false,'https://a.io') RETURNING id"), {"u": uid})).scalar_one()
    ins = text("INSERT INTO link_destinations (link_id, version, url, changed_by) VALUES (:l,1,'https://a.io',:u)")
    await db_session.execute(ins, {"l": lid, "u": uid})
    with pytest.raises(IntegrityError):
        await db_session.execute(ins, {"l": lid, "u": uid})
