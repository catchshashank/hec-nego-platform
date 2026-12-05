"""CSV exports for analysis. Column names and meanings are listed in docs/data-model.md.

turns.csv is the long, one-row-per-turn layout the Study 1 pipelines (Heddaya act
labels, Di Stasi, emotion) read. sessions.csv has one row per session.
"""

import csv
import io
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import AudioFile, NegotiationSession, Turn

TURN_COLUMNS = [
    "study_id", "session_id", "participant_id", "agent_design_id", "human_role",
    "turn_index", "speaker", "role", "start_s", "end_s", "duration_s", "text",
    "offer_value", "act_labels", "interrupted", "stt_confidence",
]

SESSION_COLUMNS = [
    "study_id", "session_id", "participant_id", "external_ref", "state",
    "human_role", "agent_role", "agent_design_id", "buyer_value", "seller_cost",
    "zone_size", "assignment_seed", "created_at", "call_started_at", "call_ended_at",
    "call_duration_s", "outcome", "agreed_price", "participant_outcome",
    "participant_price", "n_turns", "audio_participant", "audio_agent", "audio_mixed", "flags",
]


def _csv(columns: list[str], rows: Iterable[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def _iso(dt):
    return dt.isoformat() if dt else ""


def turns_csv(db: Session, study_id: str) -> str:
    q = (
        select(Turn, NegotiationSession)
        .join(NegotiationSession, Turn.session_id == NegotiationSession.id)
        .where(NegotiationSession.study_id == study_id)
        .order_by(NegotiationSession.created_at, Turn.turn_index)
    )

    def rows():
        for t, s in db.execute(q):
            yield {
                "study_id": s.study_id, "session_id": s.id, "participant_id": s.participant_id,
                "agent_design_id": s.agent_design_id, "human_role": s.human_role,
                "turn_index": t.turn_index, "speaker": t.speaker, "role": t.role,
                "start_s": t.start_ms / 1000, "end_s": t.end_ms / 1000,
                "duration_s": (t.end_ms - t.start_ms) / 1000, "text": t.text,
                "offer_value": "" if t.offer_value is None else t.offer_value,
                "act_labels": ";".join(t.act_labels or []),
                "interrupted": int(t.interrupted),
                "stt_confidence": "" if t.stt_confidence is None else t.stt_confidence,
            }

    return _csv(TURN_COLUMNS, rows())


def sessions_csv(db: Session, study_id: str) -> str:
    sessions = db.scalars(
        select(NegotiationSession)
        .where(NegotiationSession.study_id == study_id)
        .order_by(NegotiationSession.created_at)
    ).all()
    audio = {}
    for a in db.scalars(select(AudioFile).where(AudioFile.session_id.in_([s.id for s in sessions]))):
        audio[(a.session_id, a.track)] = a.uri

    def rows():
        for s in sessions:
            dur = (
                (s.call_ended_at - s.call_started_at).total_seconds()
                if s.call_started_at and s.call_ended_at else ""
            )
            yield {
                "study_id": s.study_id, "session_id": s.id, "participant_id": s.participant_id,
                "external_ref": s.external_ref or "", "state": s.state,
                "human_role": s.human_role or "", "agent_role": s.agent_role or "",
                "agent_design_id": s.agent_design_id or "",
                "buyer_value": s.buyer_value if s.buyer_value is not None else "",
                "seller_cost": s.seller_cost if s.seller_cost is not None else "",
                "zone_size": (s.buyer_value - s.seller_cost)
                if s.buyer_value is not None and s.seller_cost is not None else "",
                "assignment_seed": s.assignment_seed if s.assignment_seed is not None else "",
                "created_at": _iso(s.created_at), "call_started_at": _iso(s.call_started_at),
                "call_ended_at": _iso(s.call_ended_at), "call_duration_s": dur,
                "outcome": s.outcome or "", "agreed_price": "" if s.agreed_price is None else s.agreed_price,
                "participant_outcome": s.participant_outcome or "",
                "participant_price": "" if s.participant_price is None else s.participant_price,
                "n_turns": len(s.turns),
                "audio_participant": audio.get((s.id, "participant"), ""),
                "audio_agent": audio.get((s.id, "agent"), ""),
                "audio_mixed": audio.get((s.id, "mixed"), ""),
                "flags": ";".join(s.flags or []),
            }

    return _csv(SESSION_COLUMNS, rows())
