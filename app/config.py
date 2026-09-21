from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Opportunity Discovery System"
    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://opportunity:opportunity@localhost:5432/opportunity"
    )
    collection_interval_hours: int = Field(default=6, ge=1, le=168)
    collection_country: str = Field(default="US", pattern=r"^[A-Za-z]{2}$")
    collection_limit: int = Field(default=10, ge=1, le=50)
    db_connect_timeout: int = Field(default=3, ge=1, le=30)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        try:
            url = make_url(value.get_secret_value())
            if url.drivername != "postgresql+psycopg" or not url.database or not url.host:
                raise ValueError
        except Exception:
            raise ValueError(
                "DATABASE_URL must be a postgresql+psycopg URL with host and database"
            ) from None
        return value
