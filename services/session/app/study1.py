"""Exports in the Study 1 layout, so the existing nego-transcribe pipeline runs unchanged.

Study 1 (nego-transcribe) writes three files that every downstream script reads:

  data/04_final/turns.csv        step5_finalize.py   -> step6_export (emotion, Di Stasi, Heddaya),
                                                        step8_goemotions, build_study1_files, replications
  data/04_final/words.csv        step5_finalize.py   -> step6_export (Di Stasi pauses)
  registry/conversations.csv     step2 + step4b      -> replications, emotion analysis, concessions

This module builds the same three files, with the same columns, value formats and turn
rule: a turn is everything one speaker says until the other starts, so consecutive raw
turns by the same role are merged and `source_turns` lists the raw turns behind each one.
Column meanings: docs/data-model.md.
"""

from __future__ import annotations

import csv
import io
import zipfile
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .config import Settings
from .models import AudioFile, NegotiationSession, Turn

TURN_COLUMNS = [
    "conversation_id", "turn_idx", "role", "study_id", "start_s", "end_s", "duration_s", "text",
    "offer_value", "offer_value_auto", "heddaya_acts", "heddaya_numeric", "offer_type",
    "agreement", "short_turn", "edited", "source_turns", "reviewer",
]
WORD_COLUMNS = ["conversation_id", "word", "start", "end", "score", "turn_idx", "role", "edited_turn"]
CONVERSATION_COLUMNS = [
    "conversation_id", "session", "master_file_id", "second_file_id", "match_score",
    "buyer_study_id", "seller_study_id", "pair_confidence", "notes", "deal", "agreed_price",
    "agreement_turn", "survey_buyer", "survey_seller", "deal_check",
]


def conversation_id(s: NegotiationSession) -> str:
    return str(s.id)


def study_ids(s: NegotiationSession) -> dict[str, str]:
    """Study 1 gives each negotiator a study_id (B-3, S-25). Here the human keeps their
    participant ID and the agent is AI-<design id>."""
    ids = {s.human_role: s.participant_id, s.agent_role: f"AI-{s.agent_design_id}"}
    return {r: ids.get(r, "") for r in ("buyer", "seller")}


def _num(v: float | None) -> str:
    """Floats as pandas writes them (215000.0); empty for missing."""
    return "" if v is None else str(float(v))


def _price(v: float | None) -> str:
    """Prices in conversations.csv are written without decimals when whole (225000)."""
    if v is None:
        return ""
    return str(int(v)) if float(v).is_integer() else str(v)


def _numeric(v: float | None, divisor: float) -> str:
    if v is None:
        return ""
    x = v / divisor
    return str(int(x)) if float(x).is_integer() else f"{x:g}"


@dataclass
class _Merged:
    role: str
    raw: list[Turn] = field(default_factory=list)


def merge_turns(turns: list[Turn]) -> list[_Merged]:
    out: list[_Merged] = []
    for t in sorted(turns, key=lambda t: (t.start_ms, t.turn_index)):
        if out and out[-1].role == t.role:
            out[-1].raw.append(t)
        else:
            out.append(_Merged(t.role, [t]))
    return out


def _sessions(db: Session, study_id: str) -> list[NegotiationSession]:
    return list(
        db.scalars(
            select(NegotiationSession)
            .where(NegotiationSession.study_id == study_id,
                   NegotiationSession.human_role.is_not(None))
            .options(selectinload(NegotiationSession.turns).selectinload(Turn.words))
            .order_by(NegotiationSession.created_at)
        )
    )


def build_rows(db: Session, settings: Settings):
    """Return (turn rows, word rows, conversation rows) for the configured study."""
    sessions = _sessions(db, settings.study_id)
    audio = {
        (a.session_id, a.track): a.uri
        for a in db.scalars(select(AudioFile).where(AudioFile.session_id.in_([s.id for s in sessions])))
    }
    turn_rows, word_rows, conv_rows = [], [], []
    for s in sessions:
        cid, sid = conversation_id(s), study_ids(s)
        merged = merge_turns(s.turns)
        agreement_idx = ""
        for idx, m in enumerate(merged, start=1):
            raw = m.raw
            start, end = min(t.start_ms for t in raw) / 1000, max(t.end_ms for t in raw) / 1000
            duration = round(end - start, 2)
            offers = [t.offer_value for t in raw if t.offer_value is not None]
            acts = list(dict.fromkeys(a for t in raw for a in (t.heddaya_acts or [])))
            agreement = s.agreement_turn is not None and any(t.turn_index == s.agreement_turn for t in raw)
            if agreement:
                agreement_idx = str(idx)
            edited = any(t.edited for t in raw)
            turn_rows.append({
                "conversation_id": cid, "turn_idx": idx, "role": m.role, "study_id": sid[m.role],
                "start_s": round(start, 2), "end_s": round(end, 2), "duration_s": duration,
                "text": " ".join(t.text for t in raw),
                "offer_value": _num(offers[-1] if offers else None),
                "offer_value_auto": ", ".join(t.offer_value_auto for t in raw if t.offer_value_auto),
                "heddaya_acts": ",".join(acts),
                "heddaya_numeric": "; ".join(
                    _numeric(t.offer_value, settings.heddaya_numeric_divisor)
                    for t in raw if t.offer_value is not None
                ),
                "offer_type": "; ".join(t.offer_type for t in raw if t.offer_type),
                "agreement": agreement, "short_turn": duration <= settings.short_turn_s,
                "edited": edited, "source_turns": ",".join(str(t.turn_index) for t in raw),
                "reviewer": next((t.reviewer for t in raw if t.reviewer), ""),
            })
            for t in raw:
                for w in t.words:
                    word_rows.append({
                        "conversation_id": cid, "word": w.word,
                        "start": round(w.start_ms / 1000, 3), "end": round(w.end_ms / 1000, 3),
                        "score": "" if w.score is None else w.score, "turn_idx": idx,
                        "role": m.role, "edited_turn": edited,
                    })

        deal = {"deal": "deal", "no_deal": "no deal"}.get(s.outcome or "", "")
        reports = {s.human_role: _report(s.participant_outcome, s.participant_price),
                   s.agent_role: _report(s.outcome if s.outcome != "aborted" else None, s.agreed_price)}
        conv_rows.append({
            "conversation_id": cid, "session": s.study_id,
            "master_file_id": audio.get((s.id, "mixed"), ""),
            "second_file_id": "", "match_score": "",
            "buyer_study_id": sid["buyer"], "seller_study_id": sid["seller"],
            "pair_confidence": "high",  # one room, one recording: pairing is known
            "notes": ";".join(s.flags or []),
            "deal": deal, "agreed_price": _price(s.agreed_price), "agreement_turn": agreement_idx,
            "survey_buyer": reports.get("buyer", ""), "survey_seller": reports.get("seller", ""),
            "deal_check": _deal_check(s),
        })
    return turn_rows, word_rows, conv_rows


def _report(outcome: str | None, price: float | None) -> str:
    if outcome == "deal":
        return f"Yes {_price(price)}"
    if outcome == "no_deal":
        return "No"
    return ""


def _deal_check(s: NegotiationSession) -> str:
    """Study 1: 'ok' when the survey reports match the coded deal, else what differs."""
    if not s.participant_outcome:
        return "no survey"
    if s.participant_outcome != s.outcome:
        return f"{s.human_role} survey outcome {s.participant_outcome.replace('_', ' ')}"
    if s.outcome == "deal" and s.participant_price != s.agreed_price:
        return f"{s.human_role} survey price {_price(s.participant_price)}"
    return "ok"


def to_csv(columns: list[str], rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def bundle(db: Session, settings: Settings) -> bytes:
    """Zip laid out like the nego-transcribe folder: unzip it over a copy of that folder
    and run step 6 onwards unchanged."""
    turns, words, convs = build_rows(db, settings)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("data/04_final/turns.csv", to_csv(TURN_COLUMNS, turns))
        z.writestr("data/04_final/words.csv", to_csv(WORD_COLUMNS, words))
        z.writestr("registry/conversations.csv", to_csv(CONVERSATION_COLUMNS, convs))
    return buf.getvalue()
