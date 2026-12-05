"""Endpoints the participant web page calls. The session id (a random UUID) is the
participant's capability; it is only ever given to that participant's browser."""

import uuid
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import media
from ..assignment import NoDesignAvailable, assign
from ..config import Settings, get_settings
from ..db import get_db
from ..models import AgentDesign, Event, NegotiationSession
from ..schemas import (
    Brief,
    CallStartOut,
    EventIn,
    ParticipantConfirm,
    SessionCreate,
    SessionOut,
)
from .common import get_session_or_404, log_event, now, require_state

router = APIRouter(prefix="/v1/sessions", tags=["participant"])


def to_out(s: NegotiationSession, settings: Settings) -> SessionOut:
    out = SessionOut.model_validate(s)
    if s.human_role:
        out.brief = Brief(
            role=s.human_role,
            private_value=s.buyer_value if s.human_role == "buyer" else s.seller_cost,
            prep_seconds=settings.prep_seconds,
            call_seconds=settings.call_seconds,
        )
    if s.state == "completed" and settings.completion_redirect_url:
        sep = "&" if "?" in settings.completion_redirect_url else "?"
        out.completion_redirect_url = (
            settings.completion_redirect_url
            + sep
            + urlencode({"session_id": str(s.id), "participant_id": s.participant_id})
        )
    return out


@router.post("", response_model=SessionOut, status_code=status.HTTP_201_CREATED)
def create_or_rejoin(
    body: SessionCreate,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    """Open the session for this participant. Reopening the same link rejoins the
    same session (200) instead of creating a second one (201)."""
    existing = db.scalar(
        select(NegotiationSession).where(
            NegotiationSession.study_id == settings.study_id,
            NegotiationSession.participant_id == body.participant_id,
        )
    )
    if existing:
        response.status_code = status.HTTP_200_OK
        log_event(db, existing, "service", "session_rejoined")
        db.commit()
        return to_out(existing, settings)
    if settings.paused:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "new sessions are paused")
    s = NegotiationSession(
        study_id=settings.study_id,
        participant_id=body.participant_id,
        source=body.source,
        external_ref=body.external_ref,
    )
    db.add(s)
    db.flush()
    log_event(db, s, "service", "session_created", entry_source=body.source)
    db.commit()
    return to_out(s, settings)


@router.get("/{session_id}", response_model=SessionOut)
def get_session(
    session_id: uuid.UUID, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
):
    return to_out(get_session_or_404(db, session_id), settings)


@router.post("/{session_id}/begin", response_model=SessionOut)
def begin(
    session_id: uuid.UUID, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
):
    """Participant pressed Start: assign role, agent design and values, show the brief."""
    s = get_session_or_404(db, session_id)
    if s.state != "created":  # idempotent: a reload never re-randomises
        return to_out(s, settings)
    try:
        a = assign(db, settings)
    except NoDesignAvailable as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from e
    s.assignment_seed = a.seed
    s.human_role, s.agent_role = a.human_role, a.agent_role
    s.agent_design_id = a.agent_design_id
    s.buyer_value, s.seller_cost = a.buyer_value, a.seller_cost
    s.room_name = f"nego-{s.id}"
    s.state = "briefing"
    s.briefing_started_at = now()
    db.get(AgentDesign, a.agent_design_id).uses += 1
    log_event(db, s, "service", "assigned", human_role=a.human_role, design=a.agent_design_id)
    db.commit()
    return to_out(s, settings)


@router.post("/{session_id}/call/start", response_model=CallStartOut)
def start_call(
    session_id: uuid.UUID, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
):
    """Participant is ready to talk. Creates the room with recording attached (first call)
    or brings the agent back (rejoin), and returns a LiveKit token for the browser."""
    s = get_session_or_404(db, session_id)
    require_state(s, "briefing", "in_call")  # in_call: reconnect after a reload
    if s.state == "briefing":
        s.state = "in_call"
        s.call_started_at = now()
        log_event(db, s, "service", "call_started")
    else:
        log_event(db, s, "service", "call_rejoined")
    db.commit()
    if not media.enabled(settings):  # no LiveKit configured: tests, page-only work
        return CallStartOut(session_id=s.id, room_name=s.room_name, call_seconds=settings.call_seconds)
    try:
        url, token, what = media.start_media(settings, s.room_name, str(s.id))
    except Exception as e:
        log_event(db, s, "service", "media_error", error=repr(e))
        db.commit()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "could not start the call") from e
    log_event(db, s, "service", what, room=s.room_name, recording=settings.recording_enabled)
    db.commit()
    return CallStartOut(
        session_id=s.id, room_name=s.room_name, media_url=url, media_token=token,
        call_seconds=settings.call_seconds,
    )


@router.post("/{session_id}/call/end", response_model=SessionOut)
def end_call(
    session_id: uuid.UUID, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
):
    s = get_session_or_404(db, session_id)
    if s.state == "ended":
        return to_out(s, settings)
    require_state(s, "in_call")
    s.state = "ended"
    s.call_ended_at = now()
    log_event(db, s, "web", "call_ended")
    db.commit()
    return to_out(s, settings)


@router.post("/{session_id}/confirm", response_model=SessionOut)
def confirm(
    session_id: uuid.UUID,
    body: ParticipantConfirm,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    """Participant states the agreed price (or no deal). Returns the redirect URL."""
    s = get_session_or_404(db, session_id)
    require_state(s, "ended")
    s.participant_outcome = body.outcome
    s.participant_price = body.price
    if s.outcome and (s.outcome != body.outcome or s.agreed_price != body.price):
        s.flags = [*s.flags, "outcome_mismatch"]
    s.state = "completed"
    s.completed_at = now()
    log_event(db, s, "web", "outcome_confirmed", outcome=body.outcome, price=body.price)
    db.commit()
    return to_out(s, settings)


@router.post("/{session_id}/events", status_code=status.HTTP_204_NO_CONTENT)
def web_event(session_id: uuid.UUID, body: EventIn, db: Session = Depends(get_db)):
    s = get_session_or_404(db, session_id)
    db.add(
        Event(session_id=s.id, source="web", type=body.type, client_ts=body.client_ts,
              payload=body.payload)
    )
    db.commit()
