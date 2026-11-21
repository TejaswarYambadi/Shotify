"""Keep the test run independent of a developer's .env (Task 16a item 3).

compose.dev.yml passes the root .env into the api container (env_file), so every
setting a developer tunes locally (rate limits, GEOIP_DB_PATH, ports...) would
otherwise reach the tests. Imported by conftest BEFORE the app reads settings.
"""

from collections.abc import Iterable, MutableMapping

# Not a Settings field: the one variable the suite reads on purpose.
KEEP = frozenset({"TEST_DATABASE_URL"})


def scrub_settings_env(
    environ: MutableMapping[str, str], field_names: Iterable[str]
) -> list[str]:
    """Delete every env var naming a Settings field (case-insensitive, as
    pydantic-settings matches them) except those in KEEP. Returns the removed names.
    """
    fields = {name.upper() for name in field_names}
    removed = [k for k in environ if k.upper() in fields and k.upper() not in KEEP]
    for k in removed:
        del environ[k]
    return removed
