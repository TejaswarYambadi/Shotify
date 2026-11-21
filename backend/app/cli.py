"""`linkforge` entry point (pyproject: linkforge = "app.cli:main")."""

import typer

from app.modules.admin.cli import app as admin_app

app = typer.Typer(help="LinkForge operations.", no_args_is_help=True)
app.add_typer(admin_app, name="admin")

maintenance_app = typer.Typer(help="Scheduled maintenance.", no_args_is_help=True)
app.add_typer(maintenance_app, name="maintenance")


@maintenance_app.command("run")
def maintenance_run() -> None:
    """Purges, rollups and retention (implemented in Task 13)."""
    typer.echo("error: maintenance run is not implemented yet.", err=True)
    raise typer.Exit(2)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
