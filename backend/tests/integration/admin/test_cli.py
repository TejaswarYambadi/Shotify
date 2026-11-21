"""Admin CLI: audited operator commands (spec 11). One commit per command."""

import re

import pytest

R = ["--reason", "abuse report #1"]


async def _count_audit(sql):
    return (await sql("SELECT count(*) FROM admin_audit_log"))[0][0]


# -- operator bootstrap / management -----------------------------------------


async def test_bootstrap_make_operator_only_when_none_exist(
    cli, make_user, user_id, audit_rows
):
    await make_user("a@x.io")
    await make_user("b@x.io")

    first = await cli("admin", "make-operator", "--email", "a@x.io")
    assert first.exit_code == 0, first.stderr
    rows = await audit_rows()
    uid = await user_id("a@x.io")
    # actor == target == the new operator
    assert [(r.operator_id, r.action, r.target_type, r.target_id) for r in rows] == [
        (uid, "operator_grant", "user", uid)
    ]

    second = await cli("admin", "make-operator", "--email", "b@x.io")
    assert second.exit_code == 2
    assert "operator" in second.stderr.lower()
    assert len(await audit_rows()) == 1


async def test_make_operator_after_bootstrap_requires_operator_flag(
    cli, operator, make_user, sql, audit_rows
):
    await make_user("new@x.io")
    refused = await cli("admin", "make-operator", "--email", "new@x.io")
    assert refused.exit_code == 2

    ok = await cli(
        "admin", "make-operator", "--email", "new@x.io", "--operator", "op@x.io"
    )
    assert ok.exit_code == 0, ok.stderr
    assert (await sql("SELECT is_operator FROM users WHERE email='new@x.io'"))[0][0]
    assert [r.action for r in await audit_rows()] == ["operator_grant"]


async def test_make_operator_already_operator_is_noop_without_audit(cli, operator, sql):
    r = await cli(
        "admin", "make-operator", "--email", "op@x.io", "--operator", "op@x.io"
    )
    assert r.exit_code == 0
    assert await _count_audit(sql) == 0


async def test_make_operator_refuses_inactive_target(cli, make_user, sql):
    await make_user("s@x.io", status="suspended")
    r = await cli("admin", "make-operator", "--email", "s@x.io")
    assert r.exit_code == 2
    assert await _count_audit(sql) == 0


async def test_revoke_last_operator_refused(cli, operator, sql):
    r = await cli(
        "admin", "revoke-operator", "--email", "op@x.io", "--operator", "op@x.io", *R
    )
    assert r.exit_code == 2
    assert "last" in r.stderr.lower()
    assert (await sql("SELECT is_operator FROM users WHERE email='op@x.io'"))[0][0]
    assert await _count_audit(sql) == 0


async def test_revoke_operator_when_another_remains(
    cli, operator, make_user, sql, audit_rows
):
    await make_user("op2@x.io", operator=True)
    r = await cli(
        "admin", "revoke-operator", "--email", "op2@x.io", "--operator", "op@x.io", *R
    )
    assert r.exit_code == 0, r.stderr
    assert not (await sql("SELECT is_operator FROM users WHERE email='op2@x.io'"))[0][0]
    assert [x.action for x in await audit_rows()] == ["operator_revoke"]


async def test_revoke_refused_when_target_is_last_active_operator(
    cli, operator, make_user, sql
):
    """A suspended operator cannot act, so it does not count towards 'not the last'."""
    await make_user("susp@x.io", operator=True, status="suspended")
    r = await cli(
        "admin", "revoke-operator", "--email", "op@x.io", "--operator", "op@x.io", *R
    )
    assert r.exit_code == 2
    assert "last" in r.stderr.lower()
    assert (await sql("SELECT is_operator FROM users WHERE email='op@x.io'"))[0][0]
    assert await _count_audit(sql) == 0


async def test_revoke_inactive_operator_allowed_while_one_active_remains(
    cli, operator, make_user, sql
):
    await make_user("susp@x.io", operator=True, status="suspended")
    r = await cli(
        "admin", "revoke-operator", "--email", "susp@x.io", "--operator", "op@x.io", *R
    )
    assert r.exit_code == 0, r.stderr
    assert not (await sql("SELECT is_operator FROM users WHERE email='susp@x.io'"))[0][0]


async def test_bootstrap_allowed_when_no_ACTIVE_operator_exists(cli, make_user, sql):
    """Recovery: the only operator is suspended, so nobody could act otherwise."""
    await make_user("old@x.io", operator=True, status="suspended")
    await make_user("new@x.io")
    r = await cli("admin", "make-operator", "--email", "new@x.io")
    assert r.exit_code == 0, r.stderr
    assert (await sql("SELECT is_operator FROM users WHERE email='new@x.io'"))[0][0]


async def test_suspend_last_active_operator_refused(cli, operator, make_user, sql):
    r = await cli(
        "admin", "suspend-user", "--email", "op@x.io", "--operator", "op@x.io", *R
    )
    assert r.exit_code == 2
    assert "last" in r.stderr.lower()
    assert (await sql("SELECT status FROM users WHERE email='op@x.io'"))[0][0] == "active"
    assert await _count_audit(sql) == 0

    await make_user("op2@x.io", operator=True)
    ok = await cli(
        "admin", "suspend-user", "--email", "op@x.io", "--operator", "op2@x.io", *R
    )
    assert ok.exit_code == 0, ok.stderr
    assert (await sql("SELECT status FROM users WHERE email='op@x.io'"))[0][0] == "suspended"


async def test_revoke_non_operator_is_noop(cli, operator, make_user, sql):
    await make_user("plain@x.io")
    r = await cli(
        "admin", "revoke-operator", "--email", "plain@x.io", "--operator", "op@x.io", *R
    )
    assert r.exit_code == 0
    assert await _count_audit(sql) == 0


# -- operator validation ------------------------------------------------------


async def test_non_operator_cannot_disable_link_exit_2_and_no_audit_row(
    cli, owned_link, make_user, sql
):
    code, _ = await owned_link()
    await make_user("rando@x.io")
    r = await cli(
        "admin", "disable-link", "--code", code, "--operator", "rando@x.io", *R
    )
    assert r.exit_code == 2
    assert await _count_audit(sql) == 0
    disabled = (await sql("SELECT disabled_at FROM links WHERE code=:c", c=code))[0][0]
    assert disabled is None


@pytest.mark.parametrize(
    "who", ["ghost@x.io", "suspended-op@x.io"], ids=["unknown", "suspended-operator"]
)
async def test_unknown_or_suspended_operator_rejected(
    cli, owned_link, make_user, sql, who
):
    code, _ = await owned_link()
    await make_user("suspended-op@x.io", operator=True, status="suspended")
    r = await cli("admin", "disable-link", "--code", code, "--operator", who, *R)
    assert r.exit_code == 2
    assert await _count_audit(sql) == 0


# -- links --------------------------------------------------------------------


async def test_disable_link_blocks_redirect_and_writes_audit_row(
    cli, committed_client, owned_link, operator, user_id, audit_rows
):
    code, link_id = await owned_link()
    assert (await committed_client.get(f"/{code}")).status_code == 302

    r = await cli("admin", "disable-link", "--code", code, "--operator", "op@x.io", *R)
    assert r.exit_code == 0, r.stderr

    assert (await committed_client.get(f"/{code}")).status_code == 410
    (row,) = await audit_rows()
    assert row.operator_id == await user_id("op@x.io")
    assert (row.action, row.target_type, str(row.target_id)) == (
        "link_disable",
        "link",
        link_id,
    )
    assert row.reason == "abuse report #1"


async def test_disable_link_twice_is_idempotent(cli, owned_link, operator, sql):
    code, _ = await owned_link()
    args = ("admin", "disable-link", "--code", code, "--operator", "op@x.io", *R)
    assert (await cli(*args)).exit_code == 0
    first = (await sql("SELECT disabled_at FROM links WHERE code=:c", c=code))[0][0]
    again = await cli(*args)
    assert again.exit_code == 0
    assert (await sql("SELECT disabled_at FROM links WHERE code=:c", c=code))[0][0] == first
    assert await _count_audit(sql) == 1  # no-op writes no second audit row


async def test_enable_link_restores_redirect(
    cli, committed_client, owned_link, operator, audit_rows
):
    code, _ = await owned_link()
    base = ("--code", code, "--operator", "op@x.io", *R)
    await cli("admin", "disable-link", *base)
    r = await cli("admin", "enable-link", *base)
    assert r.exit_code == 0, r.stderr
    assert (await committed_client.get(f"/{code}")).status_code == 302
    assert [x.action for x in await audit_rows()] == ["link_disable", "link_enable"]


async def test_enable_link_that_is_also_deleted_says_it_still_410s(
    cli, committed_client, owned_link, operator, audit_rows
):
    code, link_id = await owned_link()
    base = ("--code", code, "--operator", "op@x.io", *R)
    assert (await cli("admin", "disable-link", *base)).exit_code == 0
    assert (await committed_client.delete(f"/api/v1/links/{link_id}")).status_code == 204

    shown = await cli("admin", "show-link", "--code", code)
    assert "deleted" in shown.stdout and "disabled" in shown.stdout

    r = await cli("admin", "enable-link", *base)
    assert r.exit_code == 0, r.stderr
    assert "deleted" in r.stdout.lower() and "410" in r.stdout
    assert (await committed_client.get(f"/{code}")).status_code == 410
    assert [x.action for x in await audit_rows()] == ["link_disable", "link_enable"]


async def test_enable_link_not_disabled_is_noop(cli, owned_link, operator, sql):
    code, _ = await owned_link()
    r = await cli("admin", "enable-link", "--code", code, "--operator", "op@x.io", *R)
    assert r.exit_code == 0
    assert await _count_audit(sql) == 0


async def test_deleted_link_cannot_be_disabled(
    cli, committed_client, owned_link, operator, sql
):
    code, link_id = await owned_link()
    assert (await committed_client.delete(f"/api/v1/links/{link_id}")).status_code == 204
    r = await cli("admin", "disable-link", "--code", code, "--operator", "op@x.io", *R)
    assert r.exit_code == 2
    assert "deleted" in r.stderr.lower()
    assert await _count_audit(sql) == 0


async def test_unknown_code_or_email_exit_1_with_clear_message(cli, operator, sql):
    base = ("--operator", "op@x.io", *R)
    cases = [
        ("disable-link", "--code", "nosuchcode"),
        ("enable-link", "--code", "nosuchcode"),
        ("suspend-user", "--email", "nobody@x.io"),
        ("restore-user", "--email", "nobody@x.io"),
        ("reset-password", "--email", "nobody@x.io"),
        ("revoke-operator", "--email", "nobody@x.io"),
        ("show-link", "--code", "nosuchcode"),
    ]
    for cmd in cases:
        args = cmd if cmd[0] == "show-link" else (*cmd, *base)
        r = await cli("admin", *args)
        assert r.exit_code == 1, (cmd, r.stderr)
        assert "not found" in r.stderr.lower(), cmd
    r = await cli(
        "admin", "make-operator", "--email", "nobody@x.io", "--operator", "op@x.io"
    )
    assert r.exit_code == 1
    assert await _count_audit(sql) == 0


async def test_show_link_prints_status_and_history(
    cli, committed_client, owned_link, operator, audit_rows
):
    code, link_id = await owned_link(url="https://example.com/first")
    r = await committed_client.patch(
        f"/api/v1/links/{link_id}",
        json={"destination_url": "https://example.com/second"},
    )
    assert r.status_code == 200, r.text

    out = await cli("admin", "show-link", "--code", code)
    assert out.exit_code == 0, out.stderr
    assert "status: active" in out.stdout
    assert "https://example.com/first" in out.stdout
    assert "https://example.com/second" in out.stdout

    await cli("admin", "disable-link", "--code", code, "--operator", "op@x.io", *R)
    out = await cli("admin", "show-link", "--code", code)
    assert "status: disabled" in out.stdout
    assert len(await audit_rows()) == 1  # show-link is read-only, unaudited


# -- users --------------------------------------------------------------------


async def test_suspend_user_revokes_sessions_and_410s_links_restore_reverses(
    cli, committed_client, owned_link, operator, audit_rows, sql
):
    code, _ = await owned_link()
    base = ("--email", "owner@x.io", "--operator", "op@x.io", *R)

    r = await cli("admin", "suspend-user", *base)
    assert r.exit_code == 0, r.stderr
    assert (await committed_client.get(f"/{code}")).status_code == 410
    # session was revoked: the old cookie no longer authenticates
    again = await committed_client.post(
        "/api/v1/links", json={"destination_url": "https://example.com/b"}
    )
    assert again.status_code == 401
    assert (await sql("SELECT count(*) FROM sessions"))[0][0] == 0

    r = await cli("admin", "restore-user", *base)
    assert r.exit_code == 0, r.stderr
    assert (await committed_client.get(f"/{code}")).status_code == 302
    assert [x.action for x in await audit_rows()] == ["user_suspend", "user_restore"]


async def test_suspend_and_restore_noop_cases(cli, operator, make_user, sql):
    await make_user("u@x.io")
    base = ("--email", "u@x.io", "--operator", "op@x.io", *R)
    assert (await cli("admin", "restore-user", *base)).exit_code == 0  # already active
    await cli("admin", "suspend-user", *base)
    assert (await cli("admin", "suspend-user", *base)).exit_code == 0  # already suspended
    assert await _count_audit(sql) == 1


async def test_suspend_or_restore_pending_deletion_user_refused(
    cli, operator, make_user, sql
):
    # set_status would silently cancel the user's pending deletion, so refuse.
    await make_user("gone@x.io", status="pending_deletion")
    base = ("--email", "gone@x.io", "--operator", "op@x.io", *R)
    assert (await cli("admin", "suspend-user", *base)).exit_code == 2
    assert (await cli("admin", "restore-user", *base)).exit_code == 2
    status = (await sql("SELECT status FROM users WHERE email='gone@x.io'"))[0][0]
    assert status == "pending_deletion"
    assert await _count_audit(sql) == 0


async def test_reset_password_prints_16_char_temp_and_revokes_sessions(
    cli, committed_client, owned_link, operator, audit_rows, sql
):
    await owned_link()
    r = await cli(
        "admin", "reset-password", "--email", "owner@x.io", "--operator", "op@x.io", *R
    )
    assert r.exit_code == 0, r.stderr
    temp = r.stdout.strip()
    assert re.fullmatch(r"[A-Za-z0-9]{16}", temp), "stdout must be only the password"
    assert temp not in r.stderr
    assert (await sql("SELECT count(*) FROM sessions"))[0][0] == 0
    ok = await committed_client.post(
        "/api/v1/auth/login", json={"email": "owner@x.io", "password": temp}
    )
    assert ok.status_code == 200
    (row,) = await audit_rows()
    assert row.action == "password_reset"
    assert temp not in repr(tuple(row))


async def test_reset_password_generates_distinct_passwords(cli, operator, make_user):
    await make_user("u@x.io")
    args = ("admin", "reset-password", "--email", "u@x.io", "--operator", "op@x.io", *R)
    a, b = await cli(*args), await cli(*args)
    assert a.stdout.strip() != b.stdout.strip()


# -- audit content / reason handling -----------------------------------------


async def test_audit_rows_contain_ids_only_no_emails_or_urls(
    cli, owned_link, operator, make_user, sql
):
    code, _ = await owned_link(url="https://example.com/secret-path")
    base = ("--operator", "op@x.io", *R)
    await cli("admin", "disable-link", "--code", code, *base)
    await cli("admin", "suspend-user", "--email", "owner@x.io", *base)
    await cli("admin", "reset-password", "--email", "owner@x.io", *base)
    await make_user("op2@x.io")
    await cli("admin", "make-operator", "--email", "op2@x.io", "--operator", "op@x.io")

    dump = await sql("SELECT row_to_json(a)::text FROM admin_audit_log a")
    assert len(dump) == 4
    blob = " ".join(r[0] for r in dump)
    for forbidden in ("@x.io", "example.com", "secret-path", code):
        assert forbidden not in blob
    cols = await sql(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name='admin_audit_log' ORDER BY ordinal_position"
    )
    assert [c[0] for c in cols] == [
        "id",
        "operator_id",
        "action",
        "target_type",
        "target_id",
        "reason",
        "created_at",
    ]


async def test_reason_over_500_chars_rejected_and_500_accepted(
    cli, owned_link, operator, sql
):
    code, _ = await owned_link()
    base = ("admin", "disable-link", "--code", code, "--operator", "op@x.io")
    too_long = await cli(*base, "--reason", "x" * 501)
    assert too_long.exit_code == 2
    assert "500" in too_long.stderr
    assert await _count_audit(sql) == 0
    assert (await cli(*base, "--reason", "x" * 500)).exit_code == 0
    assert (await sql("SELECT length(reason) FROM admin_audit_log"))[0][0] == 500


async def test_blank_reason_rejected(cli, owned_link, operator):
    code, _ = await owned_link()
    r = await cli(
        "admin", "disable-link", "--code", code, "--operator", "op@x.io", "--reason", "  "
    )
    assert r.exit_code == 2


async def test_failure_after_change_rolls_back_change_and_audit(
    cli, owned_link, operator, sql, monkeypatch
):
    """The change and its audit row share one transaction: no audit row, no change."""
    from app.modules.admin import repository

    async def boom(*a, **k):
        raise RuntimeError("audit insert failed")

    monkeypatch.setattr(repository, "insert_audit", boom)
    code, _ = await owned_link()
    r = await cli("admin", "disable-link", "--code", code, "--operator", "op@x.io", *R)
    assert r.exit_code != 0
    disabled = (await sql("SELECT disabled_at FROM links WHERE code=:c", c=code))[0][0]
    assert disabled is None
    assert await _count_audit(sql) == 0


async def test_unexpected_internal_error_exits_3_without_details(cli, operator, monkeypatch):
    from app.modules.admin import service

    async def boom(*a, **k):
        raise RuntimeError("secret detail user@x.io")

    monkeypatch.setattr(service, "show_link", boom)
    r = await cli("admin", "show-link", "--code", "abc1234")
    assert r.exit_code == 3
    assert "internal error (RuntimeError)" in r.stderr
    assert "nothing was changed" in r.stderr


def test_main_configures_json_logging_on_stderr(monkeypatch, capsys):
    """The traceback of an internal error goes to the JSON log on stderr, not stdout."""
    import json
    import logging

    from app import cli as root_cli
    from app.core.logging import remove_logging_handler

    handlers: list[logging.Handler] = []
    real = root_cli.configure_logging

    def spy(**kw):
        h = real(**kw)
        handlers.append(h)
        return h

    monkeypatch.setattr(root_cli, "configure_logging", spy)
    monkeypatch.setattr(root_cli, "app", lambda: logging.getLogger("x").error("probe"))
    try:
        root_cli.main()
    finally:
        for h in handlers:
            remove_logging_handler(h)
    out = capsys.readouterr()
    assert out.out == ""
    assert json.loads(out.err.strip().splitlines()[-1])["message"] == "probe"


# -- help / stub --------------------------------------------------------------


async def test_help_lists_commands_and_maintenance_group_exists(cli):
    r = await cli("admin", "--help")
    assert r.exit_code == 0
    for name in (
        "make-operator",
        "revoke-operator",
        "reset-password",
        "disable-link",
        "enable-link",
        "suspend-user",
        "restore-user",
        "show-link",
    ):
        assert name in r.stdout
    assert (await cli("maintenance", "--help")).exit_code == 0
