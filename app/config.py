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

    # Model routing: "<provider>:<model>", provider being openrouter or ollama.
    llm_route_extract: str = "ollama:qwen2.5:7b"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_api_key: SecretStr | None = None
    ollama_base_url: str = "http://host.docker.internal:11434/v1"
    # Dollars per million tokens: {"model": [prompt, completion]}.
    llm_prices: dict[str, tuple[float, float]] = {}
    llm_estimate_usd: float = Field(default=0.01, gt=0, le=1)
    daily_llm_budget_usd: float = Field(default=1.0, ge=0, le=100)
    extract_limit_per_run: int = Field(default=25, ge=0, le=200)

    # Web search: "none" until a key is configured; searches count against the run budget.
    search_provider: Literal["none", "brave"] = "none"
    brave_api_key: SecretStr | None = None
    search_price_per_1000: float = Field(default=0.0, ge=0, le=100)
    investigate_limit_per_run: int = Field(default=5, ge=0, le=50)

    @field_validator("llm_route_extract")
    @classmethod
    def validate_route(cls, value: str) -> str:
        provider, _, model = value.partition(":")
        if provider not in {"openrouter", "ollama"} or not model:
            raise ValueError("Route must be openrouter:<model> or ollama:<model>")
        return value

    def route(self, purpose: str) -> tuple[str, str]:
        provider, _, model = getattr(self, f"llm_route_{purpose}").partition(":")
        return provider, model

    def run_budget_usd(self) -> float:
        """Split the daily allowance over the scheduled runs of a day."""
        return self.daily_llm_budget_usd / max(1, 24 // self.collection_interval_hours)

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
