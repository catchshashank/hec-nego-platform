"""Minimal session service for the voice loop.

POST /api/sessions   create (or rejoin) one private room per participant, dispatch the
                     agent into it, and return a LiveKit token for the browser.
GET  /               the test page in ../web

This is the seed of the full session service (role assignment, agent-design draw,
induced values, Postgres). For now sessions are kept in memory, so a restart forgets
them; LiveKit itself still holds the rooms.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from datetime import timedelta
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from livekit import api
from pydantic import BaseModel, Field

from .recording import recording_enabled, room_egress

load_dotenv()

AGENT_NAME = os.environ.get("AGENT_NAME", "nego-agent")
LIVEKIT_URL = os.environ.get("LIVEKIT_URL", "ws://localhost:7880")
# The URL the browser uses, if different from the one the server uses (e.g. behind a proxy).
LIVEKIT_PUBLIC_URL = os.environ.get("LIVEKIT_PUBLIC_URL", LIVEKIT_URL)
ROOM_EMPTY_TIMEOUT_S = int(os.environ.get("ROOM_EMPTY_TIMEOUT_S", "300"))
WEB_DIR = Path(os.environ.get("WEB_DIR", Path(__file__).resolve().parents[2] / "web"))

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_sessions: dict[str, dict] = {}  # participant_id -> session


class CreateSession(BaseModel):
    participant_id: str = Field(description="Pseudonymous ID, e.g. the Prolific PID")
    recording_consent: bool = Field(description="Separate consent to audio recording")


class SessionOut(BaseModel):
    session_id: str
    room: str
    livekit_url: str
    token: str
    rejoined: bool


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.lkapi = api.LiveKitAPI(url=LIVEKIT_URL.replace("ws", "http", 1))
    yield
    await app.state.lkapi.aclose()


app = FastAPI(title="hec-nego session service", lifespan=lifespan)


def _token(identity: str, room: str) -> str:
    return (
        api.AccessToken()
        .with_identity(identity)
        .with_name("participant")
        .with_grants(api.VideoGrants(room_join=True, room=room, can_publish=True, can_subscribe=True))
        .with_ttl(timedelta(hours=1))
        .to_jwt()
    )


async def _dispatch(room: str, metadata: dict) -> None:
    lk: api.LiveKitAPI = app.state.lkapi
    req = api.CreateRoomRequest(name=room, metadata=json.dumps(metadata), empty_timeout=ROOM_EMPTY_TIMEOUT_S)
    if recording_enabled() and metadata.get("recording_consent"):
        req.egress.CopyFrom(room_egress(room))
    await lk.room.create_room(req)
    await lk.agent_dispatch.create_dispatch(
        api.CreateAgentDispatchRequest(agent_name=AGENT_NAME, room=room, metadata=json.dumps(metadata))
    )


async def _ensure_room_and_agent(session: dict) -> None:
    """On rejoin, bring the agent back if the room closed or the agent left."""
    lk: api.LiveKitAPI = app.state.lkapi
    rooms = await lk.room.list_rooms(api.ListRoomsRequest(names=[session["room"]]))
    if rooms.rooms:
        people = await lk.room.list_participants(api.ListParticipantsRequest(room=session["room"]))
        if any(p.kind == api.ParticipantInfo.Kind.AGENT for p in people.participants):
            return
    await _dispatch(session["room"], session["metadata"])


@app.post("/api/sessions", response_model=SessionOut)
async def create_session(body: CreateSession) -> SessionOut:
    if not _ID_RE.match(body.participant_id):
        raise HTTPException(400, "participant_id must be 1-64 letters, digits, '-' or '_'")
    if not body.recording_consent:
        # Plan rule: no call without recording consent; decliners are screened out before.
        raise HTTPException(403, "recording consent is required to take part")

    identity = f"p-{body.participant_id}"
    existing = _sessions.get(body.participant_id)
    if existing:
        await _ensure_room_and_agent(existing)
        return SessionOut(
            session_id=existing["session_id"],
            room=existing["room"],
            livekit_url=LIVEKIT_PUBLIC_URL,
            token=_token(identity, existing["room"]),
            rejoined=True,
        )

    session_id = secrets.token_hex(8)
    room = f"sess-{session_id}"
    metadata = {
        "session_id": session_id,
        "participant_id": body.participant_id,
        "recording_consent": True,
        "recording": recording_enabled(),
        "created_at": time.time(),
    }
    await _dispatch(room, metadata)
    _sessions[body.participant_id] = {"session_id": session_id, "room": room, "metadata": metadata}
    return SessionOut(
        session_id=session_id,
        room=room,
        livekit_url=LIVEKIT_PUBLIC_URL,
        token=_token(identity, room),
        rejoined=False,
    )


@app.get("/api/health")
async def health() -> dict:
    return {"ok": True, "agent_name": AGENT_NAME}


if WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
