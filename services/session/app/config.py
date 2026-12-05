"""Runtime settings. Every value can be set with an environment variable prefixed NEGO_."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEGO_", env_file=".env", extra="ignore")

    # postgresql+psycopg://user:pass@host:5432/db in Docker; SQLite works for local tests.
    database_url: str = "sqlite:///./nego.db"

    # Shared secret the voice agent sends in the X-Service-Token header
    # when it writes turns, model calls, audio files and outcomes.
    service_token: str = "dev-service-token"

    # Study design (see docs/study-config.md). Values from the build plan, decision 4 and 9.
    study_id: str = "study2-pilot"
    buyer_value_min: int = 100
    buyer_value_max: int = 200
    seller_cost_min: int = 50
    seller_cost_max: int = 150
    prep_seconds: int = 300
    call_seconds: int = 900

    # Study 1 export conventions (docs/data-model.md)
    short_turn_s: float = 1.0  # turns this short are flagged short_turn (Di Stasi backchannel cutoff)
    heddaya_numeric_divisor: float = 1.0  # Study 1 coded heddaya_numeric in thousands (use 1000 then)

    # Where Qualtrics or Prolific should send the participant after the call.
    completion_redirect_url: str = ""

    # Origins allowed to call the API from a browser (the participant page).
    cors_origins: list[str] = ["http://localhost:8080"]

    # Pause switch: when true, no new sessions are created.
    paused: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
