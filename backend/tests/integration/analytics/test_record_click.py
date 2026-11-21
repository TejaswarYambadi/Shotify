"""Click recording through the real redirect (spec 6.1 step 4, 9.4).

record_click opens its OWN session (R6 exception), so these tests run against
committed data (@pytest.mark.committed) with the test engine patched in.
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.core import db
from app.modules.analytics import public as analytics_public
from app.modules.analytics import repository
from tests.integration.analytics.conftest import dump_all_tables_as_text, fetch_clicks

IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
VISITOR_IP = "203.0.113.77"
PEER_IP = "198.51.100.23"  # the ASGI socket peer, used when no X-Real-IP is sent


@pytest.mark.committed
async def test_redirect_records_click_with_enriched_fields(
    committed_client, committed_link, engine, stub_lookup
):
    stub_lookup.answers[VISITOR_IP] = "AU"
    before = datetime.now(timezone.utc)
    r = await committed_client.get(
        f"/{committed_link.code}",
        headers={
            "X-Real-IP": VISITOR_IP,
            "User-Agent": IPHONE,
            "Referer": "https://Mail.Google.com/x?token=s3cr3t",
        },
    )
    assert r.status_code == 302
    [row] = await fetch_clicks(engine)
    assert row["link_id"] == committed_link.id
    assert row["destination_version"] == 1
    assert (row["country"], row["device_type"], row["browser"], row["os"]) == (
        "AU",
        "mobile",
        "Mobile Safari",
        "iOS",
    )
    assert row["referrer_host"] == "mail.google.com" and row["is_bot"] is False
    assert before - timedelta(seconds=1) <= row["clicked_at"] <= datetime.now(timezone.utc)
    assert set(row) == {
        "id",
        "link_id",
        "destination_version",
        "clicked_at",
        "country",
        "device_type",
        "browser",
        "os",
        "referrer_host",
        "is_bot",
    }  # no ip / user_agent / full referrer column exists


@pytest.mark.committed
async def test_no_raw_ip_persisted_anywhere(
    committed_client, committed_link, engine, stub_lookup, json_logs, caplog
):
    """Anti-goal: neither the X-Real-IP value nor the socket peer is ever stored or logged."""
    caplog.set_level(logging.DEBUG)
    stub_lookup.answers.update({VISITOR_IP: "AU", PEER_IP: "NL"})
    await committed_client.get(
        f"/{committed_link.code}",
        headers={"X-Real-IP": VISITOR_IP, "Referer": "https://a.example/p?token=s3cr3t"},
    )
    peer_transport = httpx.ASGITransport(app=committed_client.app, client=(PEER_IP, 4321))
    async with httpx.AsyncClient(transport=peer_transport, base_url="http://testserver") as c:
        assert (await c.get(f"/{committed_link.code}")).status_code == 302

    # Non-vacuous: both IPs really reached the (in-memory) country lookup ...
    assert stub_lookup.seen == [VISITOR_IP, PEER_IP]
    assert sorted(r["country"] for r in await fetch_clicks(engine)) == ["AU", "NL"]
    # ... and nowhere else.
    dump = await dump_all_tables_as_text(engine)
    assert "clicks:" in dump
    logs = json_logs.text + caplog.text
    assert json_logs.records()  # the access log did run
    for secret in (VISITOR_IP, PEER_IP, "s3cr3t"):
        assert secret not in dump
        assert secret not in logs


@pytest.mark.committed
async def test_missing_headers_still_record_click(committed_client, committed_link, engine):
    # Default (Null) lookup, no User-Agent, no Referer, no X-Real-IP.
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=committed_client.app, client=None),
        base_url="http://testserver",
    ) as c:
        c.headers.pop("User-Agent", None)
        assert (await c.get(f"/{committed_link.code}")).status_code == 302
    [row] = await fetch_clicks(engine)
    assert (
        row["country"],
        row["device_type"],
        row["browser"],
        row["os"],
        row["referrer_host"],
        row["is_bot"],
    ) == (None, "other", "Other", "Other", None, False)


@pytest.mark.committed
@pytest.mark.parametrize("raw,stored", [("au", "AU"), ("AUS", None), ("1A", None), ("", None)])
async def test_country_must_match_check_or_be_null(
    committed_client, committed_link, engine, stub_lookup, raw, stored
):
    stub_lookup.answers[VISITOR_IP] = raw
    await committed_client.get(f"/{committed_link.code}", headers={"X-Real-IP": VISITOR_IP})
    [row] = await fetch_clicks(engine)
    assert row["country"] == stored


@pytest.mark.committed
async def test_bot_click_recorded_as_bot(committed_client, committed_link, engine):
    await committed_client.get(
        f"/{committed_link.code}", headers={"User-Agent": "Slackbot-LinkExpanding 1.0"}
    )
    [row] = await fetch_clicks(engine)
    assert (row["device_type"], row["is_bot"]) == ("bot", True)


@pytest.mark.committed
async def test_redirect_succeeds_when_record_click_raises(
    committed_client, committed_link, engine, monkeypatch, json_logs
):
    async def _boom(*args, **kwargs):
        raise RuntimeError(f"insert failed for {VISITOR_IP}")  # message must never be logged

    monkeypatch.setattr(repository, "insert_click", _boom)
    r = await committed_client.get(f"/{committed_link.code}", headers={"X-Real-IP": VISITOR_IP})
    assert r.status_code == 302
    assert await fetch_clicks(engine) == []
    [rec] = [x for x in json_logs.records() if x["message"] == "click_record_failed"]
    assert rec["link_id"] == str(committed_link.id)
    assert rec["request_id"] == r.headers["X-Request-ID"]
    assert rec["error_type"] == "RuntimeError"
    assert VISITOR_IP not in json_logs.text


@pytest.mark.committed
async def test_country_lookup_failure_is_swallowed(
    committed_client, committed_link, engine, stub_lookup, json_logs
):
    def _explode(ip):
        raise ValueError(f"{ip} does not appear to be an IPv4 or IPv6 address")

    stub_lookup.country = _explode
    r = await committed_client.get(f"/{committed_link.code}", headers={"X-Real-IP": VISITOR_IP})
    assert r.status_code == 302
    assert any(x["message"] == "click_record_failed" for x in json_logs.records())
    assert VISITOR_IP not in json_logs.text


@pytest.mark.committed
async def test_record_click_never_raises_when_db_is_down(
    committed_client, committed_link, monkeypatch, json_logs
):
    def _dead_maker():
        raise ConnectionRefusedError("db down")

    monkeypatch.setattr(db, "SessionMaker", _dead_maker)
    await analytics_public.record_click(
        analytics_public.ClickInput(
            link_id=committed_link.id,
            version=1,
            ip=VISITOR_IP,
            user_agent=IPHONE,
            referer=None,
            clicked_at=datetime.now(timezone.utc),
        )
    )  # must not raise
    [rec] = [x for x in json_logs.records() if x["message"] == "click_record_failed"]
    assert rec["error_type"] == "ConnectionRefusedError"
    assert VISITOR_IP not in json_logs.text and "iPhone" not in json_logs.text


@pytest.mark.committed
async def test_unknown_link_id_is_swallowed(committed_client, json_logs):
    """FK violation (link purged between redirect and insert): logged, swallowed."""
    await analytics_public.record_click(
        analytics_public.ClickInput(
            link_id=uuid.uuid4(),
            version=1,
            ip=None,
            user_agent=None,
            referer=None,
            clicked_at=datetime.now(timezone.utc),
        )
    )
    assert any(x["message"] == "click_record_failed" for x in json_logs.records())


@pytest.mark.committed
async def test_head_request_records_nothing(committed_client, committed_link, engine):
    r = await committed_client.head(f"/{committed_link.code}", headers={"X-Real-IP": VISITOR_IP})
    assert r.status_code == 302
    assert await fetch_clicks(engine) == []


@pytest.mark.committed
async def test_each_get_records_one_click(committed_client, committed_link, engine):
    for _ in range(3):
        await committed_client.get(f"/{committed_link.code}")
    assert len(await fetch_clicks(engine)) == 3


@pytest.mark.committed
async def test_db_failure_log_carries_sqlstate_but_no_message_text(
    committed_client, json_logs
):
    """FK violation -> SQLSTATE 23503 logged; the driver message (values) is not."""
    await analytics_public.record_click(
        analytics_public.ClickInput(
            link_id=uuid.uuid4(),
            version=1,
            ip=VISITOR_IP,
            user_agent=None,
            referer=None,
            clicked_at=datetime.now(timezone.utc),
        )
    )
    [rec] = [x for x in json_logs.records() if x["message"] == "click_record_failed"]
    assert rec["sqlstate"] == "23503"
    assert "violates foreign key" not in json_logs.text and VISITOR_IP not in json_logs.text


@pytest.mark.committed
async def test_non_db_failure_log_has_no_sqlstate(committed_client, json_logs, monkeypatch):
    def _dead_maker():
        raise ConnectionRefusedError("db down")

    monkeypatch.setattr(db, "SessionMaker", _dead_maker)
    await analytics_public.record_click(
        analytics_public.ClickInput(
            link_id=uuid.uuid4(),
            version=1,
            ip=None,
            user_agent=None,
            referer=None,
            clicked_at=datetime.now(timezone.utc),
        )
    )
    [rec] = [x for x in json_logs.records() if x["message"] == "click_record_failed"]
    assert "sqlstate" not in rec


@pytest.mark.committed
async def test_dropped_clicks_are_counted_in_the_failure_log(
    committed_client, committed_link, monkeypatch, json_logs
):
    """Each click_record_failed line carries the process's running total of drops."""

    def _dead_maker():
        raise ConnectionRefusedError("db down")

    monkeypatch.setattr(db, "SessionMaker", _dead_maker)
    click = analytics_public.ClickInput(
        link_id=committed_link.id,
        version=1,
        ip=None,
        user_agent=None,
        referer=None,
        clicked_at=datetime.now(timezone.utc),
    )
    await analytics_public.record_click(click)
    await analytics_public.record_click(click)
    first, second = [x for x in json_logs.records() if x["message"] == "click_record_failed"]
    assert isinstance(first["dropped_clicks_total"], int)
    assert second["dropped_clicks_total"] == first["dropped_clicks_total"] + 1
