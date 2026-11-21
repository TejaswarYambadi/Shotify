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
    assert (
        s.ACCOUNT_PASSWORD_CHECK_PER_USER_LIMIT,
        s.ACCOUNT_PASSWORD_CHECK_WINDOW_SECONDS,
    ) == (5, 900)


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


# --- DB pool settings (Task 16a item 2) ---------------------------------------------


def test_db_pool_settings_default_to_sqlalchemy_effective_values(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", GOOD)
    s = Settings(_env_file=None)
    assert (s.DB_POOL_SIZE, s.DB_MAX_OVERFLOW, s.DB_POOL_TIMEOUT_SECONDS) == (5, 10, 30)


def test_make_engine_honours_pool_settings(monkeypatch):
    from app.core import db
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "DB_POOL_SIZE", 7)
    monkeypatch.setattr(settings, "DB_MAX_OVERFLOW", 3)
    monkeypatch.setattr(settings, "DB_POOL_TIMEOUT_SECONDS", 2.5)
    pool = db.make_engine("postgresql+asyncpg://u:p@localhost:1/db").pool
    assert (pool.size(), pool._max_overflow, pool._timeout) == (7, 3, 2.5)


# --- PUBLIC_HOST shape (Task 16a item 4) --------------------------------------------


@pytest.mark.parametrize(
    "bad", ["https://x", "http://localhost:8080", "x/y", "localhost:8080/", "x?y", "x#y", "u@x", "a b", ""]
)
def test_public_host_rejects_scheme_path_or_junk(monkeypatch, bad):
    monkeypatch.setenv("SECRET_KEY", GOOD)
    monkeypatch.setenv("PUBLIC_HOST", bad)
    with pytest.raises(ValidationError, match="PUBLIC_HOST must be a bare host"):
        Settings(_env_file=None)


@pytest.mark.parametrize("good", ["localhost:8080", "lnk.example.com", "[::1]:8080", "10.0.0.5"])
def test_public_host_accepts_bare_host_with_optional_port(monkeypatch, good):
    monkeypatch.setenv("SECRET_KEY", GOOD)
    monkeypatch.setenv("PUBLIC_HOST", good)
    assert Settings(_env_file=None).PUBLIC_HOST == good


# --- secrets hidden from repr (16a fix round 1, ruling c) ---------------------------


def test_settings_repr_hides_secret_key_and_database_url(monkeypatch):
    secret = "s3cr3t-" + "k" * 40
    url = "postgresql+asyncpg://app:db-pa55word@db.internal:5432/linkforge"
    monkeypatch.setenv("SECRET_KEY", secret)
    monkeypatch.setenv("DATABASE_URL", url)
    s = Settings(_env_file=None)
    assert (s.SECRET_KEY, s.DATABASE_URL) == (secret, url)  # values still usable
    for text_form in (repr(s), str(s)):
        assert secret not in text_form and "db-pa55word" not in text_form


# --- dotenv loading is configurable / off in tests (ruling d) ------------------------


def test_load_settings_reads_dotenv_named_by_linkforge_env_file(monkeypatch, tmp_path):
    from app.core.config import load_settings

    env = tmp_path / "custom.env"
    env.write_text("REGISTER_PER_IP_LIMIT=2\n")
    monkeypatch.setenv("LINKFORGE_ENV_FILE", str(env))
    assert load_settings().REGISTER_PER_IP_LIMIT == 2


def test_tests_never_load_a_dotenv_file(monkeypatch, tmp_path):
    """conftest sets LINKFORGE_ENV_FILE='' so even a backend/.env cannot leak in."""
    import os

    from app.core.config import load_settings

    assert os.environ["LINKFORGE_ENV_FILE"] == ""
    (tmp_path / ".env").write_text("REGISTER_PER_IP_LIMIT=2\nGEOIP_DB_PATH=/bogus\n")
    monkeypatch.chdir(tmp_path)  # a .env in the working directory, as backend/.env would be
    s = load_settings()
    assert (s.REGISTER_PER_IP_LIMIT, s.GEOIP_DB_PATH) == (10, "data/dbip-country-lite.mmdb")


# --- Task 16b: startup ValidationErrors must not echo secret input values ---------------
# pydantic includes `input_value=...` in ValidationError text by default. A bad SECRET_KEY
# (or a prod-guard failure, whose input is the WHOLE settings dict) would print secrets to
# container logs at startup.

_WEAK_BUT_SECRET = "hunter2-weak-secret"  # < 32 chars: rejected by the validator


def test_secret_key_validation_error_does_not_echo_the_value(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", _WEAK_BUT_SECRET)
    with pytest.raises(ValidationError) as exc:
        Settings(_env_file=None)
    rendered = str(exc.value) + repr(exc.value)
    assert _WEAK_BUT_SECRET not in rendered
    assert "SECRET_KEY" in rendered  # still names the failing field


def test_prod_guard_validation_error_does_not_echo_secret_key_or_db_password(monkeypatch):
    # Model-level validator: its error input is every setting, SECRET_KEY included.
    strong_secret = "S" * 24 + "-very-private-key"
    monkeypatch.setenv("SECRET_KEY", strong_secret)
    monkeypatch.setenv("ENV", "prod")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    monkeypatch.setenv("DATABASE_URL", _PROD_DB)
    with pytest.raises(ValidationError) as exc:
        Settings(_env_file=None)
    rendered = str(exc.value) + repr(exc.value)
    assert "COOKIE_SECURE must be true" in rendered
    assert strong_secret not in rendered
    assert "s3cret" not in rendered


def test_database_url_type_error_does_not_echo_the_value(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", GOOD)
    # A non-str init value forces a field-level error on DATABASE_URL itself.
    with pytest.raises(ValidationError) as exc:
        Settings(_env_file=None, DATABASE_URL=["postgresql://u:pw-in-list@h/db"])
    rendered = str(exc.value) + repr(exc.value)
    assert "pw-in-list" not in rendered
