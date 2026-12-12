"""Application settings, loaded from environment variables and the project-root `.env` file."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from typing import Annotated

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "Cosmetic Ingredient Screener"
    app_version: str = "0.1.0"

    gemini_api_key: SecretStr | None = None
    # GA Flash-Lite model per ai.google.dev/gemini-api/docs/models (checked 2026-12-23).
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_timeout_seconds: float = Field(default=90, gt=0)
    gemini_max_retries: int = Field(default=3, ge=0, le=10)

    database_url: str = "sqlite:///./cosmetic_screener.db"

    fuzzy_auto_match_threshold: float = Field(default=95, ge=0, le=100)
    fuzzy_review_threshold: float = Field(default=80, ge=0, le=100)
    # An automatic fuzzy match must beat the runner-up (a different ingredient) by at least this many points.
    fuzzy_ambiguity_margin: float = Field(default=3, ge=0, le=100)

    max_image_size_mb: float = Field(default=10, gt=0)
    log_level: str = "INFO"

    # Comma-separated list, e.g. "http://localhost:5173,http://127.0.0.1:5173".
    cors_origins: Annotated[list[str], NoDecode] = []

    # Required in the X-Admin-Key header for POST /api/v1/ingredients/import. Unset = endpoint disabled.
    admin_api_key: SecretStr | None = None

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("gemini_api_key", "admin_api_key", mode="before")
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @property
    def max_image_size_bytes(self) -> int:
        return int(self.max_image_size_mb * 1024 * 1024)

    @property
    def resolved_database_url(self) -> str:
        """Resolve a relative SQLite path against the project root, so scripts work from any directory."""
        prefix = "sqlite:///"
        if self.database_url.startswith(prefix):
            path = self.database_url[len(prefix):]
            if path and path != ":memory:" and not Path(path).is_absolute():
                return prefix + (PROJECT_ROOT / path).resolve().as_posix()
        return self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
