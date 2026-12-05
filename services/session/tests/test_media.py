"""call/start with LiveKit configured: room, recording and token (LiveKit calls stubbed)."""

import pytest

from app import media
from app.config import Settings, get_settings
from app.main import app

from test_flow import _start


@pytest.fixture()
def lk_settings():
    s = Settings(
        livekit_url="ws://lk.test:7880", livekit_public_url="wss://lk.example.eu",
        livekit_api_key="key", livekit_api_secret="secret_secret_secret_secret_32chars",
        s3_bucket="nego-audio", s3_access_key="a", s3_secret_key="b", s3_region="eu-west-3",
    )
    app.dependency_overrides[get_settings] = lambda: s
    yield s
    app.dependency_overrides.pop(get_settings, None)


def test_call_start_creates_room_and_token(client, lk_settings, monkeypatch):
    calls = []

    async def fake_ensure(settings, room, metadata):
        calls.append((room, metadata))
        return "agent_dispatched"

    monkeypatch.setattr(media, "_ensure_room_and_agent", fake_ensure)
    sid, _ = _start(client, "M1")
    r = client.post(f"/v1/sessions/{sid}/call/start")
    assert r.status_code == 200
    body = r.json()
    assert body["media_url"] == "wss://lk.example.eu" and body["media_token"]
    room, meta = calls[0]
    assert room == f"nego-{sid}" and meta == {"session_id": sid, "recording": True, "recording_consent": True}


def test_room_egress_paths(lk_settings):
    eg = media.room_egress(lk_settings, "nego-abc", "abc")
    assert eg.tracks.filepath == "sessions/abc/{publisher_identity}-{track_id}"
    assert eg.tracks.s3.region == "eu-west-3" and eg.tracks.s3.bucket == "nego-audio"
    assert eg.room.audio_only and eg.room.file_outputs[0].filepath == "sessions/abc/mixed-{time}.ogg"


def test_media_failure_returns_502(client, lk_settings, monkeypatch):
    async def boom(*a):
        raise RuntimeError("livekit down")

    monkeypatch.setattr(media, "_ensure_room_and_agent", boom)
    sid, _ = _start(client, "M2")
    assert client.post(f"/v1/sessions/{sid}/call/start").status_code == 502
