"""Researcher endpoints: exports, aborting a session. Service token required."""

import uuid

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy.orm import Session

from .. import study1
from ..auth import require_service_token
from ..config import Settings, get_settings
from ..db import get_db
from ..export import raw_turns_csv, sessions_csv
from .common import get_session_or_404, log_event, now

router = APIRouter(prefix="/v1/admin", tags=["researcher"], dependencies=[Depends(require_service_token)])


def _csv(text: str) -> PlainTextResponse:
    return PlainTextResponse(text, media_type="text/csv")


@router.get("/exports/study1.zip")
def export_study1_bundle(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    """turns.csv, words.csv and conversations.csv in the nego-transcribe folder layout."""
    return Response(
        study1.bundle(db, settings),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{settings.study_id}-study1.zip"'},
    )


@router.get("/exports/turns.csv", response_class=PlainTextResponse)
def export_turns(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Study 1 04_final/turns.csv layout."""
    return _csv(study1.to_csv(study1.TURN_COLUMNS, study1.build_rows(db, settings)[0]))


@router.get("/exports/words.csv", response_class=PlainTextResponse)
def export_words(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Study 1 04_final/words.csv layout."""
    return _csv(study1.to_csv(study1.WORD_COLUMNS, study1.build_rows(db, settings)[1]))


@router.get("/exports/conversations.csv", response_class=PlainTextResponse)
def export_conversations(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Study 1 registry/conversations.csv layout."""
    return _csv(study1.to_csv(study1.CONVERSATION_COLUMNS, study1.build_rows(db, settings)[2]))


@router.get("/exports/turns_raw.csv", response_class=PlainTextResponse)
def export_raw_turns(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    return _csv(raw_turns_csv(db, settings.study_id))


@router.get("/exports/sessions.csv", response_class=PlainTextResponse)
def export_sessions(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    return _csv(sessions_csv(db, settings.study_id))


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
