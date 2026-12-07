from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

# Prompt versions a profile's runs use instead of the defaults.
PROFILE_PROMPTS = {
    "msp": {
        "prompt_version": "observation_extractor_msp_v1",
        "generator_prompt_version": "opportunity_generator_msp_v2",
        "checker_prompt_version": "opportunity_checker_msp_v1",
    }
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Opportunity Discovery System"
    environment: Literal["development", "test", "production"] = "development"
    # Which sources and prompts a copy of the engine uses: everything, or only MSP problems.
    profile: Literal["general", "msp"] = "general"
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
    # Empty means: same as extract.
    llm_route_generate: str = ""
    llm_route_research: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    ollama_base_url: str = "http://host.docker.internal:11434/v1"
    # Dollars per million tokens: {"model": [prompt, completion]}.
    llm_prices: dict[str, tuple[float, float]] = {"anthropic/claude-haiku-5-5": (0.10, 0.50)}
    llm_estimate_usd: float = Field(default=0.01, gt=0, le=1)
    daily_llm_budget_usd: float = Field(default=1.0, ge=0, le=100)
    extract_limit_per_run: int = Field(default=25, ge=0, le=200)
    generate_limit_per_run: int = Field(default=30, ge=0, le=100)
    research_limit_per_run: int = Field(default=2, ge=0, le=10)

    # Web search: "none" until a key is configured; searches count against the run budget.
    search_provider: Literal["none", "brave"] = "none"
    brave_api_key: SecretStr | None = None
    search_price_per_1000: float = Field(default=5.0, ge=0, le=100)
    investigate_limit_per_run: int = Field(default=5, ge=0, le=50)

    # Reddit's free API: a "script" app from reddit.com/prefs/apps, app-only access.
    reddit_client_id: str | None = None
    reddit_client_secret: SecretStr | None = None
    reddit_user_agent: str = "macos:opportunity-msp:0.1"

    @field_validator("llm_route_extract", "llm_route_generate", "llm_route_research")
    @classmethod
    def validate_route(cls, value: str, info) -> str:
        if not value and info.field_name != "llm_route_extract":
            return value
        provider, _, model = value.partition(":")
        if provider not in {"openrouter", "ollama", "anthropic"} or not model:
            raise ValueError(
                "Route must be openrouter:<model>, ollama:<model> or anthropic:<model>"
            )
        return value

    def route(self, purpose: str) -> tuple[str, str]:
        route = getattr(self, f"llm_route_{purpose}") or self.llm_route_extract
        provider, _, model = route.partition(":")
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


def profile_params(settings: Settings) -> dict:
    """What every run needs to know about which copy of the engine started it."""
    return {"profile": settings.profile, **PROFILE_PROMPTS.get(settings.profile, {})}
