import pytest
from pydantic import ValidationError

from app.core.config import Settings

GOOD = "x" * 40


@pytest.mark.parametrize("bad", [None, "change-me", "short"])
def test_settings_rejects_missing_default_or_short_secret_key(monkeypatch, bad):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    if bad is not None:
        monkeypatch.setenv("SECRET_KEY", bad)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_settings_accepts_strong_secret_key(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", GOOD)
    assert Settings(_env_file=None).SECRET_KEY == GOOD


def test_rate_limit_settings_have_spec_defaults(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", GOOD)
    s = Settings(_env_file=None)
    assert (s.LOGIN_FAILED_PER_EMAIL_LIMIT, s.LOGIN_FAILED_PER_IP_LIMIT) == (5, 20)
    assert s.LOGIN_WINDOW_SECONDS == 15 * 60
    assert (s.REGISTER_PER_IP_LIMIT, s.REGISTER_WINDOW_SECONDS) == (10, 3600)
    assert (s.LINK_CREATE_PER_USER_LIMIT, s.LINK_CREATE_WINDOW_SECONDS) == (100, 3600)
    assert (s.DESTINATION_EDIT_PER_USER_LIMIT, s.DESTINATION_EDIT_WINDOW_SECONDS) == (
        60,
        3600,
    )
    assert (s.ALIAS_CHECK_PER_USER_LIMIT, s.ALIAS_CHECK_WINDOW_SECONDS) == (60, 60)


def test_rate_limit_settings_read_from_env(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", GOOD)
    monkeypatch.setenv("REGISTER_PER_IP_LIMIT", "3")
    assert Settings(_env_file=None).REGISTER_PER_IP_LIMIT == 3


_PROD_DB = "postgresql+asyncpg://app:s3cret@db.internal:5432/linkforge"
_DEV_DB = "postgresql+asyncpg://linkforge:linkforge@localhost:5432/linkforge"


def _prod(monkeypatch, **env):
    monkeypatch.setenv("SECRET_KEY", GOOD)
    monkeypatch.setenv("ENV", "prod")
    monkeypatch.setenv("COOKIE_SECURE", "true")
    monkeypatch.setenv("DATABASE_URL", _PROD_DB)
    for k, v in env.items():
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)
    return Settings(_env_file=None)


def test_prod_accepts_explicit_database_and_secure_cookie(monkeypatch):
    assert _prod(monkeypatch).ENV == "prod"


@pytest.mark.parametrize("db", [None, _DEV_DB, "postgresql+asyncpg://linkforge:linkforge@postgres:5432/linkforge"])
def test_prod_refuses_unset_or_dev_default_database_url(monkeypatch, db):
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        _prod(monkeypatch, DATABASE_URL=db)


def test_prod_refuses_insecure_cookie(monkeypatch):
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        _prod(monkeypatch, COOKIE_SECURE="false")
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        _prod(monkeypatch, COOKIE_SECURE=None)  # default is false


def test_dev_keeps_defaults(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", GOOD)
    monkeypatch.setenv("ENV", "dev")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    s = Settings(_env_file=None)
    assert s.DATABASE_URL == _DEV_DB and s.COOKIE_SECURE is False
