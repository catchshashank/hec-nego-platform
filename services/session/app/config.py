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

    # LiveKit (week 2). Leave livekit_url empty to run without voice (tests, page work).
    livekit_url: str = ""  # server-side URL, e.g. wss://<project>.livekit.cloud
    livekit_public_url: str = ""  # URL the browser uses, if different
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    agent_name: str = "nego-agent"
    room_empty_timeout_s: int = 300

    # Recording: attached to the room when it is created, written by LiveKit Egress
    # straight to EU S3-compatible storage. Consent to recording is collected in Qualtrics
    # before the participant reaches the platform.
    recording_enabled: bool = True
    s3_bucket: str = ""
    s3_region: str = "eu-central-1"
    s3_endpoint: str = ""  # empty for AWS; set for Scaleway, OVH, MinIO, SeaweedFS
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_force_path_style: bool = False
    s3_prefix: str = "sessions"


@lru_cache
def get_settings() -> Settings:
    return Settings()
