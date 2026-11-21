import os
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DEV_DATABASE_URL = "postgresql+asyncpg://linkforge:linkforge@localhost:5432/linkforge"


class Settings(BaseSettings):
    """Application settings, read from the environment or .env."""

    # hide_input_in_errors: a startup ValidationError must never echo the offending
    # value (a weak SECRET_KEY, a DATABASE_URL with its password) into container logs.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    ENV: Literal["dev", "test", "prod"] = "dev"
    # repr=False: the URL can carry the DB password; SECRET_KEY signs/HMACs. Neither
    # may appear in a repr (tracebacks, pytest failure output, debug logging).
    DATABASE_URL: str = Field(DEV_DATABASE_URL, repr=False)
    SECRET_KEY: str = Field(repr=False)  # required, no default: startup fails when missing
    ALLOWED_ORIGIN: str = "http://localhost:8080"
    PUBLIC_HOST: str = "localhost:8080"
    COOKIE_SECURE: bool = False
    SUPPORT_CONTACT: str = ""
    GEOIP_DB_PATH: str = "data/dbip-country-lite.mmdb"
    UVICORN_WORKERS: int = 2

    # SQLAlchemy pool, PER WORKER process (defaults = SQLAlchemy's own defaults, the
    # values the Task 15 baseline ran with). Keep workers * (size + overflow) plus the
    # maintenance job below Postgres max_connections (100 by default).
    DB_POOL_SIZE: int = Field(5, ge=1)
    DB_MAX_OVERFLOW: int = Field(10, ge=0)
    DB_POOL_TIMEOUT_SECONDS: float = Field(30, gt=0)
    # Logins that may hold a pooled connection at once (per-email lock wait + Argon2),
    # per worker. None = max(1, DB_POOL_SIZE // 2), leaving the rest for redirects.
    LOGIN_MAX_CONCURRENT_PER_WORKER: int | None = Field(None, ge=1)

    # Rate limits (spec 8.3, "limits are configurable"). Windows are in seconds.
    LOGIN_FAILED_PER_EMAIL_LIMIT: int = Field(5, ge=1)
    LOGIN_FAILED_PER_IP_LIMIT: int = Field(20, ge=1)
    LOGIN_WINDOW_SECONDS: int = Field(15 * 60, ge=1)
    REGISTER_PER_IP_LIMIT: int = Field(10, ge=1)
    REGISTER_WINDOW_SECONDS: int = Field(60 * 60, ge=1)
    LINK_CREATE_PER_USER_LIMIT: int = Field(100, ge=1)
    LINK_CREATE_WINDOW_SECONDS: int = Field(60 * 60, ge=1)
    DESTINATION_EDIT_PER_USER_LIMIT: int = Field(60, ge=1)
    DESTINATION_EDIT_WINDOW_SECONDS: int = Field(60 * 60, ge=1)
    ALIAS_CHECK_PER_USER_LIMIT: int = Field(60, ge=1)
    ALIAS_CHECK_WINDOW_SECONDS: int = Field(60, ge=1)
    # Failed current-password checks (change-password + deletion-request share it).
    ACCOUNT_PASSWORD_CHECK_PER_USER_LIMIT: int = Field(5, ge=1)
    ACCOUNT_PASSWORD_CHECK_WINDOW_SECONDS: int = Field(15 * 60, ge=1)

    @field_validator("SECRET_KEY")
    @classmethod
    def _secret_key_strong(cls, v: str) -> str:
        if v == "change-me" or len(v) < 32:
            raise ValueError("SECRET_KEY must be >= 32 chars and not the placeholder")
        return v

    @field_validator("PUBLIC_HOST")
    @classmethod
    def _public_host_bare(cls, v: str) -> str:
        """Host[:port] only. A scheme or path would silently defeat the
        redirect-loop check, which compares hostnames (links.validation)."""
        if not v or any(c.isspace() or c in "/?#@\\" for c in v):
            raise ValueError(
                "PUBLIC_HOST must be a bare host[:port] such as 'lnk.example.com' or "
                f"'localhost:8080', without a scheme, path, query or userinfo; got {v!r}"
            )
        return v

    @model_validator(mode="after")
    def _prod_requirements(self) -> "Settings":
        """Production must not run on dev credentials or an insecure session cookie."""
        if self.ENV == "prod":
            # Compare on the credentials part so a dev URL with another host is caught too.
            if "linkforge:linkforge@" in self.DATABASE_URL:
                raise ValueError("DATABASE_URL must be set to real credentials when ENV=prod")
            if not self.COOKIE_SECURE:
                raise ValueError("COOKIE_SECURE must be true when ENV=prod")
        return self


# Which dotenv file get_settings() reads. LINKFORGE_ENV_FILE overrides the default
# ".env" (relative to the working directory); an empty value disables dotenv
# loading entirely (the test suite sets it so a backend/.env can never leak in).
ENV_FILE_VAR = "LINKFORGE_ENV_FILE"


def settings_env_file() -> str | None:
    return os.environ.get(ENV_FILE_VAR, ".env") or None


def load_settings() -> Settings:
    """Build Settings from the environment plus the dotenv file chosen above."""
    return Settings(_env_file=settings_env_file())


@lru_cache
def get_settings() -> Settings:
    return load_settings()
