"""Settings for the voice agent, read from environment variables.

Every value that changes what a participant hears or what gets stored lives here,
so a run can be reproduced from its call log (the log stores a snapshot of this).
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class StorageConfig:
    """S3-compatible EU object storage. The agent uploads call logs here; the recordings
    themselves are written by LiveKit Egress (configured by the session service).
    Same bucket and prefix as the session service's NEGO_S3_* settings."""

    bucket: str
    region: str
    endpoint: str  # empty for AWS; set for Scaleway, OVH, MinIO, SeaweedFS, ...
    access_key: str
    secret_key: str
    force_path_style: bool
    prefix: str  # top-level folder, e.g. "sessions"

    @property
    def configured(self) -> bool:
        return bool(self.bucket and self.access_key and self.secret_key)

    def redacted(self) -> dict:
        d = asdict(self)
        d["access_key"] = "***" if self.access_key else ""
        d["secret_key"] = "***" if self.secret_key else ""
        return d


@dataclass(frozen=True)
class ModelConfig:
    stt_provider: str
    stt_model: str
    stt_language: str
    stt_base_url: str
    stt_keyterms: tuple[str, ...]
    llm_provider: str
    llm_model: str
    llm_base_url: str
    llm_temperature: float
    tts_provider: str
    tts_model: str
    tts_voice: str
    tts_base_url: str
    turn_detector: str  # "local" (on-worker model, audio stays here), "cloud", "vad" or "stt"


@dataclass(frozen=True)
class AgentConfig:
    agent_name: str
    instructions: str
    greeting: str
    product_info: str
    models: ModelConfig
    storage: StorageConfig
    require_recording_consent: bool
    log_dir: Path
    pricing: dict = field(default_factory=dict)

    def snapshot(self) -> dict:
        """What gets written to the call log: everything except secrets."""
        return {
            "agent_name": self.agent_name,
            "instructions": self.instructions,
            "greeting": self.greeting,
            "product_info": self.product_info,
            "models": asdict(self.models),
            "storage": self.storage.redacted(),
            "require_recording_consent": self.require_recording_consent,
            "pricing": self.pricing,
        }


DEFAULT_INSTRUCTIONS = (
    "You are a negotiation counterpart in a research study, speaking by voice. "
    "Keep every reply short and natural, one to three spoken sentences. "
    "Never use lists, markdown, symbols or emojis. Say numbers the way people say them aloud. "
    "This is a placeholder persona, used only when the worker runs without the session service."
)

# Placeholder until the case file exists; set PRODUCT_INFO_FILE to the real case text.
DEFAULT_PRODUCT_INFO = "A used car in good condition. No further details have been provided."

DEFAULT_GREETING = "Greet the participant briefly and ask if they are ready to start."

# Price vocabulary boosted in speech-to-text (Deepgram keyterm prompting).
DEFAULT_KEYTERMS = ("thousand", "hundred", "k", "euros", "dollars", "deal", "offer")


def _load_pricing(path: str) -> dict:
    if not path:
        return {}
    return json.loads(Path(path).read_text())


def load_config() -> AgentConfig:
    instructions_file = _env("AGENT_INSTRUCTIONS_FILE")
    instructions = (
        Path(instructions_file).read_text().strip() if instructions_file else DEFAULT_INSTRUCTIONS
    )
    keyterms_raw = _env("STT_KEYTERMS")
    keyterms = (
        tuple(t.strip() for t in keyterms_raw.split(",") if t.strip())
        if keyterms_raw
        else DEFAULT_KEYTERMS
    )
    models = ModelConfig(
        stt_provider=_env("STT_PROVIDER", "deepgram"),
        stt_model=_env("STT_MODEL", "nova-3"),
        stt_language=_env("STT_LANGUAGE", "en"),
        stt_base_url=_env("STT_BASE_URL"),
        stt_keyterms=keyterms,
        llm_provider=_env("LLM_PROVIDER", "openai"),
        llm_model=_env("LLM_MODEL", "gpt-4.1"),
        llm_base_url=_env("LLM_BASE_URL"),
        llm_temperature=float(_env("LLM_TEMPERATURE", "0.7")),
        tts_provider=_env("TTS_PROVIDER", "openai"),
        tts_model=_env("TTS_MODEL", "gpt-4o-mini-tts"),
        tts_voice=_env("TTS_VOICE", "ash"),
        tts_base_url=_env("TTS_BASE_URL"),
        turn_detector=_env("TURN_DETECTOR", "local"),
    )
    storage = StorageConfig(
        bucket=_env("S3_BUCKET"),
        region=_env("S3_REGION", "eu-central-1"),
        endpoint=_env("S3_ENDPOINT"),
        access_key=_env("S3_ACCESS_KEY"),
        secret_key=_env("S3_SECRET_KEY"),
        force_path_style=_env_bool("S3_FORCE_PATH_STYLE", False),
        prefix=_env("S3_PREFIX", "sessions").strip("/"),
    )
    return AgentConfig(
        agent_name=_env("AGENT_NAME", "nego-agent"),
        instructions=instructions,
        greeting=_env("AGENT_GREETING", DEFAULT_GREETING),
        product_info=(
            Path(_env("PRODUCT_INFO_FILE")).read_text().strip()
            if _env("PRODUCT_INFO_FILE")
            else DEFAULT_PRODUCT_INFO
        ),
        models=models,
        storage=storage,
        require_recording_consent=_env_bool("REQUIRE_RECORDING_CONSENT", True),
        log_dir=Path(_env("CALL_LOG_DIR", "call-logs")),
        pricing=_load_pricing(_env("PRICING_FILE")),
    )
