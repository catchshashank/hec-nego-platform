"""Recording setup, attached to each room when the session service creates it.

LiveKit starts these egresses itself, so nothing depends on the agent being quick:
  - every published audio track is written to its own file as soon as it is published
    (the participant's microphone and the agent's voice), and
  - an audio-only room composite writes the mixed file.

Files land in the EU bucket under <S3_PREFIX>/<room>/audio/.
"""

from __future__ import annotations

import os

from livekit import api


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def recording_enabled() -> bool:
    return _env("RECORDING_ENABLED", "true").lower() in {"1", "true", "yes", "on"}


def _s3() -> api.S3Upload:
    bucket, key, secret = _env("S3_BUCKET"), _env("S3_ACCESS_KEY"), _env("S3_SECRET_KEY")
    if not (bucket and key and secret):
        raise RuntimeError("RECORDING_ENABLED is true but S3_BUCKET / S3_ACCESS_KEY / S3_SECRET_KEY are not set")
    return api.S3Upload(
        access_key=key,
        secret=secret,
        region=_env("S3_REGION", "eu-central-1"),
        endpoint=_env("S3_ENDPOINT"),
        bucket=bucket,
        force_path_style=_env("S3_FORCE_PATH_STYLE", "false").lower() == "true",
    )


def room_egress(room_name: str) -> api.RoomEgress:
    prefix = _env("S3_PREFIX", "sessions").strip("/")
    base = f"{prefix}/{room_name}/audio" if prefix else f"{room_name}/audio"
    s3 = _s3()
    return api.RoomEgress(
        # {publisher_identity} is "p-<participant id>" for the participant and "agent-..." for the agent.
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
