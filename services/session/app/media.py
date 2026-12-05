"""LiveKit rooms, agent dispatch, participant tokens and recording (week 2).

The room for a session is created when the call starts, with recording attached, so
LiveKit writes each track from the moment it is published and nothing depends on the
agent starting quickly:
  - every audio track goes to its own file (participant microphone, agent voice), and
  - an audio-only room composite writes the mixed file.
Files land in <s3_prefix>/<session id>/ in the EU bucket. The agent reports the final
files back through POST /v1/agent/sessions/{id}/audio.
"""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta

from livekit import api

from .config import Settings


def enabled(settings: Settings) -> bool:
    return bool(settings.livekit_url and settings.livekit_api_key and settings.livekit_api_secret)


def _http_url(url: str) -> str:
    return url.replace("wss://", "https://", 1).replace("ws://", "http://", 1)


def _s3(settings: Settings) -> api.S3Upload:
    if not (settings.s3_bucket and settings.s3_access_key and settings.s3_secret_key):
        raise RuntimeError("recording is enabled but NEGO_S3_BUCKET / _ACCESS_KEY / _SECRET_KEY are not set")
    return api.S3Upload(
        access_key=settings.s3_access_key,
        secret=settings.s3_secret_key,
        region=settings.s3_region,
        endpoint=settings.s3_endpoint,
        bucket=settings.s3_bucket,
        force_path_style=settings.s3_force_path_style,
    )


def room_egress(settings: Settings, room_name: str, session_id: str) -> api.RoomEgress:
    prefix = settings.s3_prefix.strip("/")
    base = f"{prefix}/{session_id}" if prefix else session_id
    s3 = _s3(settings)
    return api.RoomEgress(
        # {publisher_identity} is "participant" for the participant and "agent-<job>" for the agent.
        tracks=api.AutoTrackEgress(filepath=f"{base}/{{publisher_identity}}-{{track_id}}", s3=s3),
        room=api.RoomCompositeEgressRequest(
            room_name=room_name,
            audio_only=True,
            file_outputs=[
                api.EncodedFileOutput(
                    file_type=api.EncodedFileType.OGG, filepath=f"{base}/mixed-{{time}}.ogg", s3=s3
                )
            ],
        ),
    )


def participant_token(settings: Settings, room_name: str, ttl_s: int) -> str:
    return (
        api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity("participant")
        .with_name("participant")
        .with_grants(api.VideoGrants(room_join=True, room=room_name, can_publish=True, can_subscribe=True))
        .with_ttl(timedelta(seconds=ttl_s))
        .to_jwt()
    )


async def _ensure_room_and_agent(settings: Settings, room_name: str, metadata: dict) -> str:
    """Creates the room (with recording) and dispatches the agent, unless an agent is
    already there. Returns what it did, for the event log."""
    async with api.LiveKitAPI(
        _http_url(settings.livekit_url), settings.livekit_api_key, settings.livekit_api_secret
    ) as lk:
        rooms = await lk.room.list_rooms(api.ListRoomsRequest(names=[room_name]))
        if rooms.rooms:
            people = await lk.room.list_participants(api.ListParticipantsRequest(room=room_name))
            if any(p.kind == api.ParticipantInfo.Kind.AGENT for p in people.participants):
                return "agent_present"
        else:
            req = api.CreateRoomRequest(
                name=room_name,
                metadata=json.dumps(metadata),
                empty_timeout=settings.room_empty_timeout_s,
            )
            if metadata.get("recording"):
                req.egress.CopyFrom(room_egress(settings, room_name, metadata["session_id"]))
            await lk.room.create_room(req)
        await lk.agent_dispatch.create_dispatch(
            api.CreateAgentDispatchRequest(
                agent_name=settings.agent_name, room=room_name, metadata=json.dumps(metadata)
            )
        )
        return "agent_dispatched"


def start_media(settings: Settings, room_name: str, session_id: str) -> tuple[str, str, str]:
    """Returns (media_url, media_token, what_happened). Called from a sync endpoint, which
    FastAPI runs in a worker thread, so a private event loop is safe here."""
    metadata = {
        "session_id": session_id,
        "recording": settings.recording_enabled,
        # Consent to recording is a precondition of reaching the platform (Qualtrics).
        "recording_consent": True,
    }
    what = asyncio.run(_ensure_room_and_agent(settings, room_name, metadata))
    token = participant_token(settings, room_name, ttl_s=settings.call_seconds + 3600)
    return settings.livekit_public_url or settings.livekit_url, token, what
