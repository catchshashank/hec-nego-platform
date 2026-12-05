"""Database tables. docs/data-model.md is the codebook for every column.

Research-critical tables (turns, audio_files, sessions' assignment columns) must keep
their column names and meanings once data collection starts.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

# SQLite only autoincrements INTEGER primary keys; Postgres gets BIGINT.
BigId = BigInteger().with_variant(Integer(), "sqlite")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AgentDesign(Base):
    """A versioned agent: prompt, model, voice and strategy settings, frozen by hash."""

    __tablename__ = "agent_designs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # e.g. "zs-seller-v1"
    agent_role: Mapped[str] = mapped_column(String(8))  # role the AI plays: buyer | seller
    version: Mapped[str] = mapped_column(String(32))
    prompt_hash: Mapped[str] = mapped_column(String(64))  # sha256 of the system prompt
    llm_model: Mapped[str] = mapped_column(String(128))  # pinned, dated snapshot
    voice_id: Mapped[str | None] = mapped_column(String(128))
    config: Mapped[dict] = mapped_column(JSON, default=dict)  # strategy params, temperatures...
    quota: Mapped[int] = mapped_column(Integer, default=0)  # max sessions; 0 = unlimited
    uses: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class NegotiationSession(Base):
    """One participant, one agent, one room."""

    __tablename__ = "sessions"
    __table_args__ = (UniqueConstraint("study_id", "participant_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    study_id: Mapped[str] = mapped_column(String(64))
    participant_id: Mapped[str] = mapped_column(String(128))  # pseudonymous (Qualtrics/Prolific)
    source: Mapped[str] = mapped_column(String(32), default="qualtrics")
    external_ref: Mapped[str | None] = mapped_column(String(128))  # e.g. Qualtrics ResponseID

    # created -> briefing -> in_call -> ended -> completed ; aborted from any state
    state: Mapped[str] = mapped_column(String(16), default="created")

    # Assignment, fixed when the participant presses Start (see app/assignment.py)
    human_role: Mapped[str | None] = mapped_column(String(8))  # buyer | seller
    agent_role: Mapped[str | None] = mapped_column(String(8))
    agent_design_id: Mapped[str | None] = mapped_column(ForeignKey("agent_designs.id"))
    buyer_value: Mapped[int | None] = mapped_column(Integer)  # buyer's walk-away (max price)
    seller_cost: Mapped[int | None] = mapped_column(Integer)  # seller's walk-away (min price)
    assignment_seed: Mapped[int | None] = mapped_column(BigInteger)
    room_name: Mapped[str | None] = mapped_column(String(128))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    briefing_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    call_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    call_ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Outcome as recorded by the agent's price extractor
    outcome: Mapped[str | None] = mapped_column(String(16))  # deal | no_deal | aborted
    agreed_price: Mapped[float | None] = mapped_column(Float)
    agreement_turn: Mapped[int | None] = mapped_column(Integer)  # raw turn_index of the acceptance
    # Outcome as confirmed by the participant on screen
    participant_outcome: Mapped[str | None] = mapped_column(String(16))
    participant_price: Mapped[float | None] = mapped_column(Float)

    flags: Mapped[list] = mapped_column(JSON, default=list)  # e.g. ["missing_track:agent"]

    turns: Mapped[list["Turn"]] = relationship(back_populates="session", order_by="Turn.turn_index")


class Event(Base):
    """Append-only log of everything that happens, stamped by the server clock."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sessions.id"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    client_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(16))  # web | agent | service
    type: Mapped[str] = mapped_column(String(64))  # e.g. page_view, call_connected, barge_in
    payload: Mapped[dict] = mapped_column(JSON, default=dict)


class Turn(Base):
    """One raw turn as the agent logged it. The Study 1 export (app/study1.py) merges
    consecutive turns by the same speaker into speaker-change turns, as Study 1 did."""

    __tablename__ = "turns"
    __table_args__ = (UniqueConstraint("session_id", "turn_index"),)

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sessions.id"), index=True)
    turn_index: Mapped[int] = mapped_column(Integer)  # 1-based raw turn id, in speaking order
    speaker: Mapped[str] = mapped_column(String(8))  # human | agent
    role: Mapped[str] = mapped_column(String(8))  # buyer | seller
    start_ms: Mapped[int] = mapped_column(Integer)  # ms since call start, shared recording clock
    end_ms: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    offer_value: Mapped[float | None] = mapped_column(Float)  # real offer in this turn, currency units
    offer_value_auto: Mapped[str | None] = mapped_column(String(256))  # all numbers the extractor saw
    heddaya_acts: Mapped[list] = mapped_column(JSON, default=list)  # codes n r p c a e
    offer_type: Mapped[str | None] = mapped_column(String(32))  # opening offer | counteroffer | ...
    interrupted: Mapped[bool] = mapped_column(Boolean, default=False)  # cut off by barge-in
    stt_confidence: Mapped[float | None] = mapped_column(Float)
    edited: Mapped[bool] = mapped_column(Boolean, default=False)  # text corrected by a reviewer
    reviewer: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    session: Mapped[NegotiationSession] = relationship(back_populates="turns")
    words: Mapped[list["Word"]] = relationship(
        back_populates="turn", order_by="Word.word_index", cascade="all, delete-orphan"
    )


class Word(Base):
    """Word timings from speech-to-text (human) or TTS alignment (agent). Study 1 words.csv;
    the Di Stasi pause measures need them."""

    __tablename__ = "words"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    turn_id: Mapped[int] = mapped_column(ForeignKey("turns.id"), index=True)
    word_index: Mapped[int] = mapped_column(Integer)
    word: Mapped[str] = mapped_column(String(128))
    start_ms: Mapped[int] = mapped_column(Integer)  # same clock as the turn
    end_ms: Mapped[int] = mapped_column(Integer)
    score: Mapped[float | None] = mapped_column(Float)  # STT word confidence

    turn: Mapped[Turn] = relationship(back_populates="words")


class ModelCall(Base):
    """Every speech-to-text, LLM, extractor and text-to-speech call."""

    __tablename__ = "model_calls"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sessions.id"), index=True)
    turn_index: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))  # stt | llm | extractor | tts
    provider: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(128))
    model_version: Mapped[str | None] = mapped_column(String(128))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    audio_seconds: Mapped[float | None] = mapped_column(Float)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    guardrail_flags: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AudioFile(Base):
    """A recorded track in EU object storage. One row per track per session."""

    __tablename__ = "audio_files"
    __table_args__ = (UniqueConstraint("session_id", "track"),)

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sessions.id"), index=True)
    track: Mapped[str] = mapped_column(String(16))  # participant | agent | mixed
    uri: Mapped[str] = mapped_column(String(512))  # s3://bucket/sessions/<id>/<track>.ogg
    format: Mapped[str] = mapped_column(String(16), default="ogg")
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
