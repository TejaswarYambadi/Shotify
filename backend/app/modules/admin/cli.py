"""`linkforge admin ...` commands (spec 11). Thin: parse args, run one service call.

Each command = one asyncio.run, one engine, one session, one transaction (the service
commits; any exception rolls back, so no audit row without its change).

Exit codes: 0 success or idempotent no-op, 1 target not found, 2 unauthorized operator /
invalid state / bad --reason, 3 unexpected internal error.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, TypeVar

import typer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import make_engine
from app.modules.admin import service
from app.modules.admin.service import AdminError, Outcome

logger = logging.getLogger(__name__)

EXIT_INTERNAL = 3

app = typer.Typer(
    help="Audited operator commands. Shell access is the real gate; "
    "--operator is a second, audited layer.",
    no_args_is_help=True,
)

T = TypeVar("T")

EmailOpt = Annotated[str, typer.Option("--email", help="Target user's email.")]
CodeOpt = Annotated[str, typer.Option("--code", help="Short code or alias of the link.")]
OperatorOpt = Annotated[
    str, typer.Option("--operator", help="Email of an ACTIVE operator performing this.")
]
ReasonOpt = Annotated[
    str, typer.Option("--reason", help="Why (required, max 500 chars; stored in the audit log).")
]


async def _with_session(work: Callable[[AsyncSession], Awaitable[T]]) -> T:
    # A fresh engine per command: asyncio.run() gets a new loop each time, and pooled
    # asyncpg connections must not outlive the loop that created them.
    engine = make_engine()
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            try:
                return await work(session)
            except BaseException:
                await session.rollback()
                raise
    finally:
        await engine.dispose()


def _run(work: Callable[[AsyncSession], Awaitable[T]]) -> T:
    """Run one command's work; translate expected errors into exit codes + stderr."""
    try:
        return asyncio.run(_with_session(work))
    except AdminError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(exc.exit_code) from exc
    except Exception as exc:
        # The traceback goes to the JSON log handler that app.cli.main() installs on
        # STDERR (SQL parameters are hidden by make_engine; exception messages are not
        # filtered). The human-readable line below names only the exception type.
        logger.exception("admin command failed")
        typer.echo(f"error: internal error ({type(exc).__name__}); nothing was changed.", err=True)
        raise typer.Exit(EXIT_INTERNAL) from exc


def _finish(outcome: Outcome) -> None:
    if outcome.secret is not None:
        typer.echo(outcome.message, err=True)
        typer.echo(
            "The temporary password below is shown ONCE; pass it to the user out of band.",
            err=True,
        )
        typer.echo(outcome.secret)  # stdout carries only the password (scriptable)
    else:
        typer.echo(outcome.message)


def _email(value: str) -> str:
    return value.strip().lower()


@app.command("make-operator")
def make_operator(
    email: EmailOpt,
    operator: Annotated[
        str | None,
        typer.Option(
            "--operator",
            help="Acting operator. Omit ONLY for the first-ever operator (bootstrap).",
        ),
    ] = None,
    reason: Annotated[str | None, typer.Option("--reason", help="Optional note.")] = None,
) -> None:
    """Grant the operator role. Bootstrap (no --operator) works only while none exists."""
    _finish(
        _run(
            lambda s: service.make_operator(
                s, _email(email), _email(operator) if operator else None, reason
            )
        )
    )


@app.command("revoke-operator")
def revoke_operator(email: EmailOpt, operator: OperatorOpt, reason: ReasonOpt) -> None:
    """Revoke the operator role. Refuses to remove the last operator."""
    _finish(
        _run(lambda s: service.revoke_operator(s, _email(email), _email(operator), reason))
    )


@app.command("reset-password")
def reset_password(email: EmailOpt, operator: OperatorOpt, reason: ReasonOpt) -> None:
    """Set a random 16-char temporary password (printed once) and revoke all sessions."""
    _finish(
        _run(lambda s: service.reset_password(s, _email(email), _email(operator), reason))
    )


@app.command("disable-link")
def disable_link(code: CodeOpt, operator: OperatorOpt, reason: ReasonOpt) -> None:
    """Disable a link: its short URL answers 410 until re-enabled."""
    _finish(
        _run(lambda s: service.disable_link(s, code.strip().lower(), _email(operator), reason))
    )


@app.command("enable-link")
def enable_link(code: CodeOpt, operator: OperatorOpt, reason: ReasonOpt) -> None:
    """Re-enable a disabled link."""
    _finish(
        _run(lambda s: service.enable_link(s, code.strip().lower(), _email(operator), reason))
    )


@app.command("suspend-user")
def suspend_user(email: EmailOpt, operator: OperatorOpt, reason: ReasonOpt) -> None:
    """Suspend a user: sessions are revoked and all their links answer 410."""
    _finish(
        _run(lambda s: service.suspend_user(s, _email(email), _email(operator), reason))
    )


@app.command("restore-user")
def restore_user(email: EmailOpt, operator: OperatorOpt, reason: ReasonOpt) -> None:
    """Restore a suspended user (their links redirect again)."""
    _finish(
        _run(lambda s: service.restore_user(s, _email(email), _email(operator), reason))
    )


@app.command("show-link")
def show_link(code: CodeOpt) -> None:
    """Print a link's status and destination history. Read-only; not audited."""
    typer.echo(_run(lambda s: service.show_link(s, code.strip().lower())))
