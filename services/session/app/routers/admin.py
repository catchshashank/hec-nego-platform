"""Researcher endpoints: exports, pause switch and aborting a session. Service token required."""

import uuid

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from ..auth import require_service_token
from ..config import Settings, get_settings
from ..db import get_db
from ..export import sessions_csv, turns_csv
from .common import get_session_or_404, log_event, now

router = APIRouter(prefix="/v1/admin", tags=["researcher"], dependencies=[Depends(require_service_token)])


@router.get("/exports/turns.csv", response_class=PlainTextResponse)
def export_turns(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    return PlainTextResponse(turns_csv(db, settings.study_id), media_type="text/csv")


@router.get("/exports/sessions.csv", response_class=PlainTextResponse)
def export_sessions(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    return PlainTextResponse(sessions_csv(db, settings.study_id), media_type="text/csv")


@router.post("/sessions/{session_id}/abort", status_code=204)
def abort(session_id: uuid.UUID, reason: str = "", db: Session = Depends(get_db)):
    s = get_session_or_404(db, session_id)
    if s.state in ("completed", "aborted"):
        return
    s.state = "aborted"
    s.outcome = s.outcome or "aborted"
    s.call_ended_at = s.call_ended_at or (now() if s.call_started_at else None)
    log_event(db, s, "service", "aborted", reason=reason)
    db.commit()
