"""`linkforge` entry point (pyproject: linkforge = "app.cli:main")."""

import asyncio
import logging
import sys
from datetime import datetime, timezone

import typer

from app.core.db import make_engine
from app.core.logging import configure_logging
from app.modules.admin import maintenance
from app.modules.admin.cli import EXIT_INTERNAL
from app.modules.admin.cli import app as admin_app

logger = logging.getLogger(__name__)

app = typer.Typer(help="LinkForge operations.", no_args_is_help=True)
app.add_typer(admin_app, name="admin")

maintenance_app = typer.Typer(help="Scheduled maintenance.", no_args_is_help=True)
app.add_typer(maintenance_app, name="maintenance")


async def _run_maintenance() -> maintenance.MaintenanceReport:
    # Fresh engine per invocation: pooled asyncpg connections must not outlive the loop.
    engine = make_engine()
    try:
        return await maintenance.run(datetime.now(timezone.utc), engine)
    finally:
        await engine.dispose()


@maintenance_app.command("run")
def maintenance_run() -> None:
    """Purges, rollups and retention (hourly; idempotent; skipped if a run is active).

    Exit 0: done, or skipped because another run holds the lock. Exit 3: unexpected
    error, or some items failed (the rest still ran; details in the JSON log).
    """
    try:
        report = asyncio.run(_run_maintenance())
    except Exception as exc:
        logger.exception("maintenance_run_failed")
        typer.echo(f"error: maintenance failed ({type(exc).__name__}); see the log.", err=True)
        raise typer.Exit(EXIT_INTERNAL) from exc
    if report.skipped:
        typer.echo("maintenance skipped: another run holds the lock. " + report.summary())
        return
    typer.echo("maintenance done: " + report.summary())
    if report.failures:
        typer.echo(f"error: {report.failures} item(s) failed; see the log.", err=True)
        raise typer.Exit(EXIT_INTERNAL)


def main() -> None:
    # JSON logs to STDERR: stdout stays clean for scriptable output (reset-password
    # prints only the temporary password there).
    configure_logging(stream=sys.stderr)
    app()


if __name__ == "__main__":
    main()
