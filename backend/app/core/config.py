from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, read from the environment or .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    ENV: Literal["dev", "test", "prod"] = "dev"
    DATABASE_URL: str = "postgresql+asyncpg://linkforge:linkforge@localhost:5432/linkforge"
    SECRET_KEY: str  # required, no default: startup fails when missing
    ALLOWED_ORIGIN: str = "http://localhost:8080"
    PUBLIC_HOST: str = "localhost:8080"
    COOKIE_SECURE: bool = False
    SUPPORT_CONTACT: str = ""
    GEOIP_DB_PATH: str = "data/dbip-country-lite.mmdb"
    UVICORN_WORKERS: int = 2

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

    @field_validator("SECRET_KEY")
    @classmethod
    def _secret_key_strong(cls, v: str) -> str:
        if v == "change-me" or len(v) < 32:
            raise ValueError("SECRET_KEY must be >= 32 chars and not the placeholder")
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
