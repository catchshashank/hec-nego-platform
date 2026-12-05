import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ..models import Event, NegotiationSession


def now() -> datetime:
    return datetime.now(timezone.utc)


def get_session_or_404(db: Session, session_id: uuid.UUID) -> NegotiationSession:
    s = db.get(NegotiationSession, session_id)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "session not found")
    return s


def require_state(s: NegotiationSession, *allowed: str) -> None:
    if s.state not in allowed:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"session is '{s.state}', expected one of {list(allowed)}"
        )


def log_event(db: Session, s: NegotiationSession, source: str, type_: str, **payload) -> None:
    db.add(Event(session_id=s.id, source=source, type=type_, payload=payload))
