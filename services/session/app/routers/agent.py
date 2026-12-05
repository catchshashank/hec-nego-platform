"""Endpoints the voice agent calls. All need the X-Service-Token header."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import require_service_token
from ..config import Settings, get_settings
from ..db import get_db
from ..models import AgentDesign, AudioFile, Event, ModelCall, Turn, Word
from ..schemas import (
    AgentDesignIn,
    AgentDesignOut,
    AgentOutcome,
    AgentSessionOut,
    AudioFileIn,
    EventIn,
    ModelCallIn,
    TurnIn,
    TurnOut,
)
from .common import get_session_or_404, log_event, now, require_state

router = APIRouter(prefix="/v1/agent", tags=["agent"], dependencies=[Depends(require_service_token)])


@router.get("/sessions/{session_id}", response_model=AgentSessionOut)
def agent_session(
    session_id: uuid.UUID, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
):
    s = get_session_or_404(db, session_id)
    if s.state == "created":
        raise HTTPException(status.HTTP_409_CONFLICT, "session has no assignment yet")
    return AgentSessionOut(
        id=s.id, state=s.state, human_role=s.human_role, agent_role=s.agent_role,
        agent_design_id=s.agent_design_id, buyer_value=s.buyer_value,
        seller_cost=s.seller_cost, room_name=s.room_name, call_seconds=settings.call_seconds,
    )


@router.post("/sessions/{session_id}/turns", response_model=TurnOut, status_code=201)
def add_turn(session_id: uuid.UUID, body: TurnIn, db: Session = Depends(get_db)):
    s = get_session_or_404(db, session_id)
    require_state(s, "in_call", "ended", "completed")
    expected_speaker_role = s.human_role if body.speaker == "human" else s.agent_role
    if body.role != expected_speaker_role:
        raise HTTPException(422, f"{body.speaker} plays {expected_speaker_role} in this session")
    t = Turn(session_id=s.id, **body.model_dump(exclude={"words"}))
    t.words = [Word(word_index=i, **w.model_dump()) for i, w in enumerate(body.words)]
    db.add(t)
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(409, f"turn {body.turn_index} already recorded") from e
    return TurnOut.model_validate(t)


@router.get("/sessions/{session_id}/turns", response_model=list[TurnOut])
def list_turns(session_id: uuid.UUID, db: Session = Depends(get_db)):
    get_session_or_404(db, session_id)
    rows = db.scalars(select(Turn).where(Turn.session_id == session_id).order_by(Turn.turn_index))
    return [TurnOut.model_validate(t) for t in rows]


@router.post("/sessions/{session_id}/model-calls", status_code=204)
def add_model_call(session_id: uuid.UUID, body: ModelCallIn, db: Session = Depends(get_db)):
    s = get_session_or_404(db, session_id)
    db.add(ModelCall(session_id=s.id, **body.model_dump()))
    db.commit()


@router.post("/sessions/{session_id}/audio", status_code=204)
def add_audio(session_id: uuid.UUID, body: AudioFileIn, db: Session = Depends(get_db)):
    """Register (or replace) a recorded track once it is uploaded to object storage."""
    s = get_session_or_404(db, session_id)
    row = db.scalar(
        select(AudioFile).where(AudioFile.session_id == s.id, AudioFile.track == body.track)
    )
    if row is None:
        db.add(AudioFile(session_id=s.id, **body.model_dump()))
    else:
        for k, v in body.model_dump().items():
            setattr(row, k, v)
    log_event(db, s, "agent", "audio_registered", track=body.track)
    db.commit()


@router.post("/sessions/{session_id}/outcome", status_code=204)
def agent_outcome(session_id: uuid.UUID, body: AgentOutcome, db: Session = Depends(get_db)):
    """The agent's record of how the call ended. Also ends the call if still running."""
    s = get_session_or_404(db, session_id)
    require_state(s, "in_call", "ended", "completed")
    if body.outcome == "deal" and body.agreed_price is None:
        raise HTTPException(422, "agreed_price is required when outcome is deal")
    s.outcome, s.agreed_price = body.outcome, body.agreed_price
    s.agreement_turn = body.agreement_turn
    s.flags = [*s.flags, *body.flags]
    if s.participant_outcome and (
        s.participant_outcome != body.outcome or s.participant_price != body.agreed_price
    ):
        s.flags = [*s.flags, "outcome_mismatch"]
    if s.state == "in_call":
        s.state = "ended"
        s.call_ended_at = now()
    log_event(db, s, "agent", "outcome_recorded", outcome=body.outcome, price=body.agreed_price)
    db.commit()


@router.post("/sessions/{session_id}/events", status_code=204)
def agent_event(session_id: uuid.UUID, body: EventIn, db: Session = Depends(get_db)):
    s = get_session_or_404(db, session_id)
    db.add(Event(session_id=s.id, source="agent", type=body.type, client_ts=body.client_ts,
                 payload=body.payload))
    db.commit()


@router.put("/designs/{design_id}", response_model=AgentDesignOut)
def upsert_design(design_id: str, body: AgentDesignIn, db: Session = Depends(get_db)):
    """Register an agent design in the pool. Use counts are kept on update."""
    if body.id != design_id:
        raise HTTPException(422, "id in path and body differ")
    d = db.get(AgentDesign, design_id)
    if d is None:
        d = AgentDesign(**body.model_dump(), uses=0)
        db.add(d)
    else:
        for k, v in body.model_dump().items():
            setattr(d, k, v)
    db.commit()
    return AgentDesignOut.model_validate(d)


@router.get("/designs", response_model=list[AgentDesignOut])
def list_designs(db: Session = Depends(get_db)):
    return [AgentDesignOut.model_validate(d) for d in db.scalars(select(AgentDesign))]
