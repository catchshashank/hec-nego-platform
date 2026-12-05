"""Request and response bodies. These are the documented interface between the
web page, the voice agent and the session service (see docs/session-api.md)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Role = Literal["buyer", "seller"]
State = Literal["created", "briefing", "in_call", "ended", "completed", "aborted"]
Outcome = Literal["deal", "no_deal", "aborted"]
Track = Literal["participant", "agent", "mixed"]


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---- web page ---------------------------------------------------------------


class SessionCreate(BaseModel):
    participant_id: str = Field(min_length=1, max_length=128)
    source: str = "qualtrics"
    external_ref: str | None = None


class Brief(BaseModel):
    """What the participant sees during the prep time. The agent's value is never here."""

    role: Role
    private_value: int  # buyer: most you can pay; seller: least you can accept
    prep_seconds: int
    call_seconds: int


class SessionOut(_Out):
    id: uuid.UUID
    participant_id: str
    state: State
    human_role: Role | None = None
    brief: Brief | None = None
    room_name: str | None = None
    created_at: datetime
    briefing_started_at: datetime | None = None
    call_started_at: datetime | None = None
    call_ended_at: datetime | None = None
    completion_redirect_url: str | None = None


class CallStartOut(BaseModel):
    session_id: uuid.UUID
    room_name: str
    # Filled in once LiveKit is wired up (week 2): a short-lived token for this room.
    media_url: str | None = None
    media_token: str | None = None
    call_seconds: int


class ParticipantConfirm(BaseModel):
    outcome: Literal["deal", "no_deal"]
    price: float | None = None

    @model_validator(mode="after")
    def _price_with_deal(self) -> "ParticipantConfirm":
        if self.outcome == "deal" and self.price is None:
            raise ValueError("price is required when outcome is deal")
        return self


class EventIn(BaseModel):
    type: str = Field(min_length=1, max_length=64)
    client_ts: datetime | None = None
    payload: dict = Field(default_factory=dict)


# ---- voice agent -----------------------------------------------------------


class AgentSessionOut(_Out):
    """Everything the agent needs to run the call, including both private values."""

    id: uuid.UUID
    state: State
    human_role: Role
    agent_role: Role
    agent_design_id: str
    buyer_value: int
    seller_cost: int
    room_name: str
    call_seconds: int


HeddayaAct = Literal["n", "r", "p", "c", "a", "e"]  # new, repeat, push, comparison, allowance, end
OfferType = Literal["opening offer", "counteroffer", "repeat offer", "acceptance"]


class WordIn(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    word: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    score: float | None = None


class TurnIn(BaseModel):
    turn_index: int = Field(ge=1)
    speaker: Literal["human", "agent"]
    role: Role
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    text: str
    offer_value: float | None = None
    offer_value_auto: str | None = None
    heddaya_acts: list[HeddayaAct] = Field(default_factory=list)
    offer_type: OfferType | None = None
    interrupted: bool = False
    stt_confidence: float | None = Field(default=None, ge=0, le=1)
    words: list[WordIn] = Field(default_factory=list)

    @model_validator(mode="after")
    def _order(self) -> "TurnIn":
        if self.end_ms < self.start_ms:
            raise ValueError("end_ms must be >= start_ms")
        return self


class TurnOut(TurnIn, _Out):
    session_id: uuid.UUID
    edited: bool = False


class ModelCallIn(BaseModel):
    turn_index: int | None = None
    kind: Literal["stt", "llm", "extractor", "tts"]
    provider: str
    model: str
    model_version: str | None = None
    params: dict = Field(default_factory=dict)
    latency_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    audio_seconds: float | None = None
    cost_usd: float | None = None
    guardrail_flags: list[str] = Field(default_factory=list)
    error: str | None = None


class AudioFileIn(BaseModel):
    track: Track
    uri: str
    format: str = "ogg"
    duration_ms: int | None = None
    sha256: str | None = None


class AgentOutcome(BaseModel):
    outcome: Outcome
    agreed_price: float | None = None
    agreement_turn: int | None = Field(default=None, ge=1)  # raw turn_index of the acceptance
    flags: list[str] = Field(default_factory=list)


class AgentDesignIn(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    agent_role: Role
    version: str
    prompt_hash: str
    llm_model: str
    voice_id: str | None = None
    config: dict = Field(default_factory=dict)
    quota: int = Field(default=0, ge=0)
    active: bool = True


class AgentDesignOut(AgentDesignIn, _Out):
    uses: int
