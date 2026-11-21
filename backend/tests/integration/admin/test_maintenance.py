"""Maintenance job (spec 6.4, 6.5, 9.4, 11): purges, rollups and retention.

Time is passed in (NOW) and rows are inserted with backdated timestamps, so every
test is deterministic. Most tests run the steps on the rolled-back test connection
(each step's commit only releases a savepoint); the advisory-lock tests use real
committed connections.
"""

import json
import logging
import uuid
from datetime import date, datetime, time, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.modules.admin import maintenance
from tests.integration.links.conftest import register_and_login

UTC = timezone.utc
NOW = datetime(2026, 11, 21, 10, 30, tzinfo=UTC)
TODAY = NOW.date()


def days_ago(n: float, at: time | None = None) -> datetime:
    if at is None:
        return NOW - timedelta(days=n)
    return datetime.combine(TODAY - timedelta(days=int(n)), at, tzinfo=UTC)


# -- helpers -----------------------------------------------------------------------


@pytest.fixture
def run(db_session):
    """Run every maintenance step on the test connection (savepoint per 'commit')."""
    sessions = async_sessionmaker(
        bind=db_session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )

    async def _run(now: datetime = NOW) -> maintenance.MaintenanceReport:
        return await maintenance.run_steps(sessions, now)

    return _run


async def q(session, stmt: str, **params):
    return (await session.execute(text(stmt), params)).all()


async def scalar(session, stmt: str, **params):
    return (await session.execute(text(stmt), params)).scalar_one()


async def add_user(
    session, email: str, *, status: str = "active", requested: datetime | None = None
) -> uuid.UUID:
    return await scalar(
        session,
        "INSERT INTO users (name, email, password_hash, status, deletion_requested_at) "
        "VALUES ('Ada', :e, 'x', :s, :r) RETURNING id",
        e=email,
        s=status,
        r=requested,
    )


async def add_link(
    session, owner: uuid.UUID, code: str, *, deleted: datetime | None = None
) -> uuid.UUID:
    await session.execute(text("INSERT INTO short_codes (code) VALUES (:c)"), {"c": code})
    link_id = await scalar(
        session,
        "INSERT INTO links (owner_id, code, is_custom_alias, destination_url, deleted_at) "
        "VALUES (:o, :c, false, 'https://example.com/p', :d) RETURNING id",
        o=owner,
        c=code,
        d=deleted,
    )
    await session.execute(
        text(
            "INSERT INTO link_destinations (link_id, version, url, changed_by) "
            "VALUES (:l, 1, 'https://example.com/p', :o)"
        ),
        {"l": link_id, "o": owner},
    )
    return link_id


async def add_clicks(session, link_id, when: datetime, n: int = 1, *, bot: bool = False):
    for _ in range(n):
        await session.execute(
            text(
                "INSERT INTO clicks (link_id, destination_version, clicked_at, country, "
                "device_type, browser, os, referrer_host, is_bot) "
                "VALUES (:l, 1, :t, 'US', :d, 'Chrome', 'Windows', NULL, :b)"
            ),
            {"l": link_id, "t": when, "d": "bot" if bot else "desktop", "b": bot},
        )


async def daily(session, link_id) -> dict[date, tuple[int, int]]:
    rows = await q(
        session,
        "SELECT day, clicks, bot_clicks FROM click_daily WHERE link_id = :l ORDER BY day",
        l=link_id,
    )
    return {r.day: (r.clicks, r.bot_clicks) for r in rows}


# -- link purge (6.4) ----------------------------------------------------------------


async def test_link_deleted_31_days_ago_is_purged_and_code_retired(db_session, run):
    owner = await add_user(db_session, "o@x.io")
    link = await add_link(db_session, owner, "gone-link", deleted=days_ago(31))
    await add_clicks(db_session, link, days_ago(40), 3)
    await db_session.execute(
        text("INSERT INTO click_daily VALUES (:l, :d, 3, 0)"),
        {"l": link, "d": TODAY - timedelta(days=40)},
    )

    report = await run()

    assert report.links_purged == 1
    assert report.clicks_deleted_for_purge == 3
    assert await scalar(db_session, "SELECT count(*) FROM links WHERE id = :l", l=link) == 0
    for table in ("clicks", "click_daily", "link_destinations"):
        n = await scalar(db_session, f"SELECT count(*) FROM {table} WHERE link_id = :l", l=link)
        assert n == 0, table
    retired = await scalar(
        db_session, "SELECT retired_at FROM short_codes WHERE code = 'gone-link'"
    )
    assert retired == NOW
    assert await scalar(db_session, "SELECT count(*) FROM users WHERE id = :o", o=owner) == 1


@pytest.mark.parametrize("age", [timedelta(days=29), timedelta(days=30)])
async def test_link_deleted_29_days_ago_is_kept(db_session, run, age):
    """Still restorable (restore window is >= now - 30d), so never purged."""
    owner = await add_user(db_session, "o@x.io")
    link = await add_link(db_session, owner, "keep-link", deleted=NOW - age)
    await add_clicks(db_session, link, days_ago(3), 2)

    report = await run()

    assert report.links_purged == 0
    assert await scalar(db_session, "SELECT count(*) FROM links WHERE id = :l", l=link) == 1
    assert await scalar(db_session, "SELECT count(*) FROM clicks WHERE link_id = :l", l=link) == 2
    assert (
        await scalar(db_session, "SELECT retired_at FROM short_codes WHERE code = 'keep-link'")
        is None
    )


async def test_active_and_disabled_links_are_never_purged(db_session, run):
    owner = await add_user(db_session, "o@x.io")
    active = await add_link(db_session, owner, "active-1")
    disabled = await add_link(db_session, owner, "disabled-1")
    await db_session.execute(
        text("UPDATE links SET disabled_at = :t WHERE id = :l"),
        {"t": days_ago(400), "l": disabled},
    )
    report = await run()
    assert report.links_purged == 0
    assert await scalar(
        db_session, "SELECT count(*) FROM links WHERE id IN (:a, :b)", a=active, b=disabled
    ) == 2


async def test_purged_code_cannot_be_reused(client, db_session, run):
    await register_and_login(client, "owner@x.io")
    r = await client.post(
        "/api/v1/links",
        json={"destination_url": "https://example.com/a", "alias": "spring-sale"},
    )
    assert r.status_code == 201, r.text
    await db_session.execute(
        text("UPDATE links SET deleted_at = :t WHERE code = 'spring-sale'"),
        {"t": datetime.now(UTC) - timedelta(days=31)},
    )
    # release db_session's savepoint: the API's rollback on the 409 below would
    # otherwise roll back the purge nested inside it
    await db_session.commit()

    report = await run(datetime.now(UTC))
    assert report.links_purged == 1

    again = await client.post(
        "/api/v1/links",
        json={"destination_url": "https://example.com/b", "alias": "spring-sale"},
    )
    assert again.status_code == 409
    assert again.json()["code"] == "alias_taken"
    assert (await client.get("/spring-sale")).status_code == 410  # retired, not 404


async def test_purge_deletes_clicks_in_batches(db_session, run, monkeypatch):
    """With a batch of 2, five clicks need three batches; all go, the link goes last."""
    monkeypatch.setattr(maintenance, "BATCH_SIZE", 2)
    owner = await add_user(db_session, "o@x.io")
    link = await add_link(db_session, owner, "batchy", deleted=days_ago(31))
    await add_clicks(db_session, link, days_ago(5), 5)

    from app.modules.analytics import public as analytics

    calls: list[int] = []
    real = analytics.delete_clicks_for_link

    async def spy(session, link_id, batch=5000):
        n = await real(session, link_id, batch)
        calls.append(n)
        return n

    monkeypatch.setattr(maintenance.analytics, "delete_clicks_for_link", spy)
    report = await run()

    assert calls == [2, 2, 1]
    assert report.clicks_deleted_for_purge == 5
    assert report.links_purged == 1


async def test_one_failing_link_does_not_stop_the_others(db_session, run, monkeypatch, caplog):
    owner = await add_user(db_session, "o@x.io")
    bad = await add_link(db_session, owner, "bad-link", deleted=days_ago(31))
    good = await add_link(db_session, owner, "good-link", deleted=days_ago(32))
    real = maintenance.links.purge_link

    async def flaky(session, link_id, now, **kw):
        if link_id == bad:
            raise RuntimeError("boom")
        return await real(session, link_id, now, **kw)

    monkeypatch.setattr(maintenance.links, "purge_link", flaky)
    with caplog.at_level(logging.ERROR, logger="app.modules.admin.maintenance"):
        report = await run()

    assert report.links_purged == 1 and report.failures == 1
    assert await scalar(db_session, "SELECT count(*) FROM links WHERE id = :l", l=good) == 0
    assert await scalar(db_session, "SELECT count(*) FROM links WHERE id = :l", l=bad) == 1
    # the failed link's code was NOT retired (its transaction rolled back as a whole)
    assert (
        await scalar(db_session, "SELECT retired_at FROM short_codes WHERE code = 'bad-link'")
        is None
    )
    failures = [r for r in caplog.records if r.message == "maintenance_item_failed"]
    assert failures
    # type only: no exception message text, no traceback (it can carry IDs via DETAIL)
    for r in failures:
        assert r.error_type == "RuntimeError"
        assert not r.exc_info and "boom" not in r.getMessage()


# -- account purge (6.4) -------------------------------------------------------------


async def test_account_purge_removes_user_links_clicks_and_retires_codes(db_session, run):
    gone = await add_user(db_session, "gone@x.io", status="pending_deletion",
                          requested=days_ago(31))
    waiting = await add_user(db_session, "wait@x.io", status="pending_deletion",
                             requested=days_ago(29))
    active = await add_user(db_session, "active@x.io")
    l1 = await add_link(db_session, gone, "gone-a")
    l2 = await add_link(db_session, gone, "gone-b", deleted=days_ago(2))
    lw = await add_link(db_session, waiting, "wait-a")
    la = await add_link(db_session, active, "active-a")
    for link in (l1, l2, lw, la):
        await add_clicks(db_session, link, days_ago(3), 2)
    await db_session.execute(
        text(
            "INSERT INTO sessions (token_hash, user_id, expires_at) "
            "VALUES ('\\x01', :u, :e)"
        ),
        {"u": gone, "e": NOW + timedelta(days=1)},
    )

    report = await run()

    assert report.users_purged == 1
    assert report.links_purged == 2
    assert await scalar(db_session, "SELECT count(*) FROM users WHERE id = :u", u=gone) == 0
    assert await scalar(
        db_session, "SELECT count(*) FROM links WHERE owner_id = :u", u=gone
    ) == 0
    assert await scalar(
        db_session, "SELECT count(*) FROM clicks WHERE link_id IN (:a, :b)", a=l1, b=l2
    ) == 0
    assert await scalar(db_session, "SELECT count(*) FROM sessions WHERE user_id = :u", u=gone) == 0
    retired = await q(
        db_session,
        "SELECT code, retired_at FROM short_codes WHERE code IN ('gone-a', 'gone-b') "
        "ORDER BY code",
    )
    assert [(r.code, r.retired_at) for r in retired] == [("gone-a", NOW), ("gone-b", NOW)]
    # the 29-day request and the active user are untouched
    for uid, link in ((waiting, lw), (active, la)):
        assert await scalar(db_session, "SELECT count(*) FROM users WHERE id = :u", u=uid) == 1
        assert await scalar(
            db_session, "SELECT count(*) FROM clicks WHERE link_id = :l", l=link
        ) == 2


async def test_account_purge_skipped_when_deletion_cancelled_mid_run(
    db_session, run, monkeypatch
):
    """The user is re-checked (and row-locked) in every purge transaction."""
    uid = await add_user(db_session, "u@x.io", status="pending_deletion",
                         requested=days_ago(31))
    await add_link(db_session, uid, "u-link")
    real = maintenance.auth.users_due_for_purge

    async def due_then_cancel(session, now):
        ids = await real(session, now)
        await session.execute(
            text("UPDATE users SET status = 'active', deletion_requested_at = NULL")
        )
        await session.commit()  # the user cancels right after being selected
        return ids

    monkeypatch.setattr(maintenance.auth, "users_due_for_purge", due_then_cancel)
    report = await run()

    assert report.users_purged == 0 and report.links_purged == 0
    assert await scalar(db_session, "SELECT count(*) FROM users WHERE id = :u", u=uid) == 1
    assert await scalar(db_session, "SELECT count(*) FROM links WHERE owner_id = :u", u=uid) == 1


async def test_user_restored_between_link_purge_batches_keeps_links_and_account(
    db_session, run, monkeypatch
):
    """Purging is batched across transactions; the user is re-checked under a row lock
    at the start of every one, so a restore between batches stops the purge there."""
    monkeypatch.setattr(maintenance, "BATCH_SIZE", 2)
    uid = await add_user(db_session, "u@x.io", status="pending_deletion",
                         requested=days_ago(31))
    l1 = await add_link(db_session, uid, "u-one")
    l2 = await add_link(db_session, uid, "u-two")
    await add_clicks(db_session, l1, days_ago(3), 3)
    await add_clicks(db_session, l2, days_ago(3), 3)

    real = maintenance.analytics.delete_clicks_for_link
    calls: list[int] = []

    async def batch_then_restore(session, link_id, batch=5000):
        n = await real(session, link_id, batch)
        calls.append(n)
        if len(calls) == 1:  # the user cancels right after the first batch
            await session.execute(
                text(
                    "UPDATE users SET status = 'active', deletion_requested_at = NULL "
                    "WHERE id = :u"
                ),
                {"u": uid},
            )
        return n

    monkeypatch.setattr(maintenance.analytics, "delete_clicks_for_link", batch_then_restore)
    report = await run()

    assert calls == [2]  # no further batch ran after the restore
    assert report.users_purged == 0 and report.links_purged == 0 and report.failures == 0
    assert await scalar(db_session, "SELECT status FROM users WHERE id = :u", u=uid) == "active"
    rows = await q(
        db_session,
        "SELECT l.code, sc.retired_at, (SELECT count(*) FROM clicks c WHERE c.link_id = l.id) n "
        "FROM links l JOIN short_codes sc ON sc.code = l.code WHERE l.owner_id = :u "
        "ORDER BY l.code",
        u=uid,
    )
    assert [(r.code, r.retired_at, r.n) for r in rows] == [
        ("u-one", None, 1),
        ("u-two", None, 3),
    ]


async def test_user_restored_before_final_step_is_not_deleted(db_session, run, monkeypatch):
    """Re-checked (locked) immediately before purge_user too."""
    uid = await add_user(db_session, "u@x.io", status="pending_deletion",
                         requested=days_ago(31))
    await add_link(db_session, uid, "u-one")
    real = maintenance.links.purge_link

    async def purge_then_restore(session, link_id, now, **kw):
        ok = await real(session, link_id, now, **kw)
        await session.execute(
            text("UPDATE users SET status = 'active', deletion_requested_at = NULL")
        )
        return ok

    monkeypatch.setattr(maintenance.links, "purge_link", purge_then_restore)
    report = await run()
    assert report.links_purged == 1 and report.users_purged == 0 and report.failures == 0
    assert await scalar(db_session, "SELECT status FROM users WHERE id = :u", u=uid) == "active"


# -- rollup and raw-click retention (6.5) ---------------------------------------------


async def test_rollup_writes_click_daily_then_deletes_clicks_older_than_365d(db_session, run):
    owner = await add_user(db_session, "o@x.io")
    link = await add_link(db_session, owner, "stats")
    old_day = TODAY - timedelta(days=400)
    await add_clicks(db_session, link, days_ago(400, time(23, 59)), 2)
    await add_clicks(db_session, link, days_ago(400, time(0, 0)), 1, bot=True)
    await add_clicks(db_session, link, days_ago(2, time(12)), 4)
    await add_clicks(db_session, link, days_ago(1, time(23, 59, 59)), 1, bot=True)
    await add_clicks(db_session, link, days_ago(0, time(0, 5)), 7)  # today: not complete
    # the cutoff is midnight UTC 365 days back: that day is kept, the one before goes
    await add_clicks(db_session, link, days_ago(365, time(0, 0)), 1)
    await add_clicks(db_session, link, days_ago(366, time(23, 59)), 1)

    report = await run()

    assert await daily(db_session, link) == {
        old_day: (3, 1),
        TODAY - timedelta(days=366): (1, 0),
        TODAY - timedelta(days=365): (1, 0),
        TODAY - timedelta(days=2): (4, 0),
        TODAY - timedelta(days=1): (1, 1),
    }
    assert report.days_rolled == 5
    assert report.clicks_expired == 4
    remaining = await q(
        db_session, "SELECT clicked_at FROM clicks WHERE link_id = :l ORDER BY 1", l=link
    )
    assert min(r.clicked_at for r in remaining) == days_ago(365, time(0, 0))
    assert len(remaining) == 1 + 4 + 1 + 7


async def test_rollup_is_idempotent_on_second_run(db_session, run):
    owner = await add_user(db_session, "o@x.io")
    link = await add_link(db_session, owner, "stats")
    await add_clicks(db_session, link, days_ago(400, time(8)), 3)
    await add_clicks(db_session, link, days_ago(1, time(8)), 2)

    await run()
    first = await daily(db_session, link)
    second_report = await run()

    assert await daily(db_session, link) == first
    assert second_report.clicks_expired == 0
    assert second_report.links_purged == second_report.users_purged == 0


async def test_rollup_recomputes_recent_days_when_late_clicks_arrive(db_session, run):
    owner = await add_user(db_session, "o@x.io")
    link = await add_link(db_session, owner, "stats")
    await add_clicks(db_session, link, days_ago(1, time(23, 59, 59)), 2)
    await run()
    await add_clicks(db_session, link, days_ago(1, time(23, 59, 59)), 1)  # recorded late
    await run(NOW + timedelta(hours=1))
    assert await daily(db_session, link) == {TODAY - timedelta(days=1): (3, 0)}


async def test_rollup_never_overwrites_a_finalised_day_older_than_retention(db_session, run):
    """A crash mid-deletion leaves a partly deleted old day: its total must survive."""
    owner = await add_user(db_session, "o@x.io")
    link = await add_link(db_session, owner, "stats")
    old_day = TODAY - timedelta(days=400)
    await db_session.execute(
        text("INSERT INTO click_daily VALUES (:l, :d, 10, 2)"), {"l": link, "d": old_day}
    )
    await add_clicks(db_session, link, days_ago(400, time(9)), 1)  # 9 already deleted

    report = await run()

    assert await daily(db_session, link) == {old_day: (10, 2)}
    assert report.clicks_expired == 1


async def test_clicks_expire_in_batches(db_session, run, monkeypatch):
    monkeypatch.setattr(maintenance, "BATCH_SIZE", 2)
    owner = await add_user(db_session, "o@x.io")
    link = await add_link(db_session, owner, "stats")
    await add_clicks(db_session, link, days_ago(380), 5)
    report = await run()
    assert report.clicks_expired == 5
    assert await scalar(db_session, "SELECT count(*) FROM clicks") == 0
    assert await daily(db_session, link) == {TODAY - timedelta(days=380): (5, 0)}


# -- sessions, attempts, audit (9.4) --------------------------------------------------


async def test_expired_sessions_and_old_auth_attempts_deleted(db_session, run):
    uid = await add_user(db_session, "o@x.io")
    sessions = [
        (b"\x01", NOW - timedelta(minutes=1), NOW - timedelta(hours=1)),  # absolute expiry
        (b"\x02", NOW + timedelta(days=5), NOW - timedelta(days=8)),  # idle > 7 days
        (b"\x03", NOW + timedelta(days=5), NOW - timedelta(days=1)),  # live
    ]
    for token, expires, seen in sessions:
        await db_session.execute(
            text(
                "INSERT INTO sessions (token_hash, user_id, expires_at, last_seen_at) "
                "VALUES (:t, :u, :e, :s)"
            ),
            {"t": token, "u": uid, "e": expires, "s": seen},
        )
    for when in (NOW - timedelta(hours=25), NOW - timedelta(hours=23)):
        await db_session.execute(
            text(
                "INSERT INTO auth_attempts (kind, email_lower, ip_hmac, outcome, "
                "attempted_at) VALUES ('login', 'o@x.io', '\\x00', 'failed', :t)"
            ),
            {"t": when},
        )

    report = await run()

    assert report.sessions_and_attempts_deleted == 3
    assert await scalar(db_session, "SELECT count(*) FROM sessions") == 1
    assert await scalar(db_session, "SELECT count(*) FROM auth_attempts") == 1


async def test_audit_rows_older_than_730_days_deleted(db_session, run, monkeypatch):
    monkeypatch.setattr(maintenance, "BATCH_SIZE", 2)
    for age in (731, 731, 740, 729, 1):
        await db_session.execute(
            text(
                "INSERT INTO admin_audit_log (operator_id, action, target_type, target_id, "
                "created_at) VALUES (uuidv7(), 'link_disable', 'link', uuidv7(), :t)"
            ),
            {"t": NOW - timedelta(days=age)},
        )
    report = await run()
    assert report.audit_rows_deleted == 3
    assert await scalar(db_session, "SELECT count(*) FROM admin_audit_log") == 2


# -- summary log ----------------------------------------------------------------------


async def test_run_logs_one_json_summary_with_counts_only(db_session, run, caplog):
    owner = await add_user(db_session, "secret-owner@x.io")
    await add_link(db_session, owner, "secret-code", deleted=days_ago(31))
    with caplog.at_level(logging.INFO, logger="app.modules.admin.maintenance"):
        await run()
    summaries = [r for r in caplog.records if r.message == "maintenance_run"]
    assert len(summaries) == 1
    fields = summaries[0].__dict__["maintenance"]
    assert fields["links_purged"] == 1 and fields["skipped"] is False
    dumped = json.dumps(fields)
    for leak in ("secret-owner", "secret-code", "example.com", str(owner)):
        assert leak not in dumped


# -- advisory lock (11) ----------------------------------------------------------------


@pytest.mark.committed
async def test_concurrent_runs_second_is_skipped(committed_client, engine):
    async with engine.connect() as holder:
        got = (
            await holder.execute(
                text("SELECT pg_try_advisory_lock(hashtext('linkforge_maintenance'))")
            )
        ).scalar_one()
        assert got is True
        report = await maintenance.run(NOW, engine)
        assert report.skipped is True
        assert report.links_purged == 0
        await holder.execute(
            text("SELECT pg_advisory_unlock(hashtext('linkforge_maintenance'))")
        )

    ran = await maintenance.run(NOW, engine)
    assert ran.skipped is False
    # the lock is released after a run, so the next one is not skipped either
    again = await maintenance.run(NOW, engine)
    assert again.skipped is False


@pytest.mark.committed
async def test_lock_released_even_when_a_run_crashes(committed_client, engine, monkeypatch):
    async def boom(sessions, now):
        raise RuntimeError("crash")

    monkeypatch.setattr(maintenance, "run_steps", boom)
    with pytest.raises(RuntimeError):
        await maintenance.run(NOW, engine)
    monkeypatch.undo()
    assert (await maintenance.run(NOW, engine)).skipped is False


# -- CLI ---------------------------------------------------------------------------------


@pytest.mark.committed
async def test_cli_maintenance_run_prints_summary_exit_0(cli):
    r = await cli("maintenance", "run")
    assert r.exit_code == 0, r.stderr
    assert "links_purged=0" in r.stdout and "skipped=False" in r.stdout


@pytest.mark.committed
async def test_cli_maintenance_run_skipped_exit_0(cli, monkeypatch):
    async def skipped(now, engine):
        return maintenance.MaintenanceReport(skipped=True)

    monkeypatch.setattr(maintenance, "run", skipped)
    r = await cli("maintenance", "run")
    assert r.exit_code == 0
    assert "skipped" in r.stdout.lower()


@pytest.mark.committed
async def test_cli_maintenance_run_exit_3_on_error_or_failures(cli, monkeypatch):
    async def crash(now, engine):
        raise RuntimeError("db gone")

    monkeypatch.setattr(maintenance, "run", crash)
    r = await cli("maintenance", "run")
    assert r.exit_code == 3
    assert "RuntimeError" in r.stderr

    async def partial(now, engine):
        return maintenance.MaintenanceReport(links_purged=1, failures=2)

    monkeypatch.setattr(maintenance, "run", partial)
    r = await cli("maintenance", "run")
    assert r.exit_code == 3
    assert "failures=2" in r.stdout


async def test_item_failure_log_carries_sqlstate_but_no_message(run, monkeypatch, caplog):
    """A DBAPIError-like failure logs its SQLSTATE code only, never the driver text."""

    class _Orig(Exception):
        sqlstate = "23503"

    class _DBAPIErrorLike(Exception):
        def __init__(self):
            super().__init__("DETAIL: Key (link_id)=(secret-row-id) is not present")
            self.orig = _Orig("insert or update violates foreign key constraint")

    async def _fail(*args, **kwargs):
        raise _DBAPIErrorLike()

    monkeypatch.setattr(maintenance, "_expire_audit", _fail)
    with caplog.at_level(logging.ERROR, logger="app.modules.admin.maintenance"):
        report = await run()

    assert report.failures == 1
    [rec] = [r for r in caplog.records if r.message == "maintenance_item_failed"]
    assert rec.step == "audit_expiry" and rec.sqlstate == "23503"
    assert rec.error_type == "_DBAPIErrorLike"
    assert not rec.exc_info
    assert "secret-row-id" not in caplog.text and "foreign key" not in caplog.text
