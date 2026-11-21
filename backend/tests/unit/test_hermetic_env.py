"""Task 16a item 3: developer .env values must not leak into the test run."""

from app.core.config import Settings, get_settings
from tests.hermetic import scrub_settings_env


def test_scrub_removes_every_settings_field_but_keeps_test_database_url():
    env = {
        "REGISTER_PER_IP_LIMIT": "1",
        "geoip_db_path": "/bogus/path.mmdb",  # pydantic-settings matches case-insensitively
        "SECRET_KEY": "dev-key-from-dotenv-xxxxxxxxxxxxxxxxxxxxxxxx",
        "TEST_DATABASE_URL": "postgresql+asyncpg://u:p@h/db",
        "PATH": "/usr/bin",
    }
    removed = scrub_settings_env(env, Settings.model_fields)
    assert env == {"TEST_DATABASE_URL": "postgresql+asyncpg://u:p@h/db", "PATH": "/usr/bin"}
    assert sorted(removed) == ["REGISTER_PER_IP_LIMIT", "SECRET_KEY", "geoip_db_path"]


def test_suite_runs_on_settings_defaults_not_developer_env():
    """Holds even when the container env sets e.g. REGISTER_PER_IP_LIMIT=1."""
    s = get_settings()
    for name in ("REGISTER_PER_IP_LIMIT", "GEOIP_DB_PATH", "UVICORN_WORKERS", "SUPPORT_CONTACT"):
        assert getattr(s, name) == Settings.model_fields[name].default, name
