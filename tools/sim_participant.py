"""Simulated participant for smoke tests: joins a session like the browser does and
publishes audio (a WAV file, or a test tone), then leaves.

  python tools/sim_participant.py --pid sim-01 --seconds 20
  python tools/sim_participant.py --pid sim-02 --wav tests/hello_offer.wav

Goes through the participant API like the web page: create session, begin, call/start.
Needs the session service running with LiveKit configured (default http://localhost:8000).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import urllib.request
import wave

import numpy as np
from livekit import rtc

SR = 48000
FRAME = SR // 100  # 10 ms


def _post(opener, url: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(body or {}).encode(), headers={"Content-Type": "application/json"}
    )
    with opener.open(req) as r:
        return json.loads(r.read())


def create_session(base: str, pid: str) -> dict:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    s = _post(opener, f"{base}/v1/sessions", {"participant_id": pid})
    _post(opener, f"{base}/v1/sessions/{s['id']}/begin")
    c = _post(opener, f"{base}/v1/sessions/{s['id']}/call/start")
    if not c.get("media_token"):
        raise SystemExit("call/start returned no media token: is NEGO_LIVEKIT_URL set?")
    return c


def load_wav(path: str) -> np.ndarray:
    with wave.open(path) as w:
        assert w.getsampwidth() == 2, "16-bit WAV only"
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        if w.getnchannels() > 1:
            data = data.reshape(-1, w.getnchannels())[:, 0]
        if w.getframerate() != SR:  # crude resample, fine for a smoke test
            idx = np.linspace(0, len(data) - 1, int(len(data) * SR / w.getframerate()))
            data = data[idx.astype(int)]
        return data


def tone(seconds: float) -> np.ndarray:
    """1 s of 440 Hz, 1 s of silence, repeated."""
    t = np.arange(int(SR * seconds)) / SR
    on = (np.floor(t) % 2 == 0)
    return (0.3 * 32767 * np.sin(2 * math.pi * 440 * t) * on).astype(np.int16)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--pid", default="sim-01")
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--wav")
    args = ap.parse_args()

    c = create_session(args.base, args.pid)
    print("session", c["session_id"], "room", c["room_name"])
    room = rtc.Room()
    await room.connect(c["media_url"], c["media_token"])
    source = rtc.AudioSource(SR, 1)
    track = rtc.LocalAudioTrack.create_audio_track("microphone", source)
    opts = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
    pub = await room.local_participant.publish_track(track, opts)
    print("published", pub.sid)

    audio = load_wav(args.wav) if args.wav else tone(args.seconds)
    total = max(len(audio), int(SR * args.seconds))
    audio = np.concatenate([audio, np.zeros(total - len(audio), dtype=np.int16)])
    for i in range(0, len(audio) - FRAME + 1, FRAME):
        frame = rtc.AudioFrame(audio[i : i + FRAME].tobytes(), SR, 1, FRAME)
        await source.capture_frame(frame)
    await room.disconnect()
    print("left room")


if __name__ == "__main__":
    asyncio.run(main())
