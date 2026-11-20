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
