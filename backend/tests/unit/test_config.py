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
