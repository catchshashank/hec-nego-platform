"""Checks that the session is being recorded, and records the outcome in the call log.

LiveKit starts the recordings itself (the session service attaches them to the room;
see session_service/recording.py), so a slow agent start can never cut the first
seconds. The agent's job here is to verify and report:

  - shortly after the call starts: is every audio track being recorded? (recording_check)
  - at the end: stop the mixed recording, wait for every file to finish uploading, and log
    each file with its server start/end times (epoch ns) so tracks can be lined up with
    each other and with turns. A missing or failed track is logged as recording_incomplete,
    so the session can be flagged and excluded.
"""

from __future__ import annotations

import asyncio
import logging

from livekit import api
from livekit.protocol import egress as egress_proto

logger = logging.getLogger("nego-agent.recording")

_RUNNING = ("EGRESS_STARTING", "EGRESS_ACTIVE", "EGRESS_ENDING")


def egress_info_to_dict(info: egress_proto.EgressInfo) -> dict:
    if info.HasField("room_composite"):
        source, track_sid = "room_composite", None
    elif info.HasField("track"):
        source, track_sid = "track", info.track.track_id
    else:
        source, track_sid = "other", None
    return {
        "egress_id": info.egress_id,
        "source": source,
        "track_sid": track_sid,
        "status": egress_proto.EgressStatus.Name(info.status),
        "started_at_ns": info.started_at,
        "ended_at_ns": info.ended_at,
        "error": info.error,
        "files": [
            {
                "filename": f.filename,
                "location": f.location,
                "size": f.size,
                "duration_ns": f.duration,
                "started_at_ns": f.started_at,
                "ended_at_ns": f.ended_at,
            }
            for f in info.file_results
        ],
    }


class RecordingMonitor:
    def __init__(self, lkapi: api.LiveKitAPI, room_name: str, on_event):
        self._lkapi = lkapi
        self._room = room_name
        self._on_event = on_event  # callback(type: str, payload: dict) into the call log
        self.track_owner: dict[str, str] = {}  # audio track sid -> "participant" | "agent"

    def track_published(self, track_sid: str, owner: str) -> None:
        self.track_owner[track_sid] = owner

    def _label(self, e: dict) -> str:
        if e["source"] == "room_composite":
            return "mixed"
        return self.track_owner.get(e["track_sid"] or "", "other")

    async def list(self) -> list[dict]:
        resp = await self._lkapi.egress.list_egress(api.ListEgressRequest(room_name=self._room))
        out = []
        for info in resp.items:
            e = egress_info_to_dict(info)
            e["label"] = self._label(e)
            out.append(e)
        return out

    async def check(self) -> list[str]:
        """Logs which recordings are running; returns the expected ones that are missing."""
        try:
            items = await self.list()
        except Exception as e:
            self._on_event("recording_error", {"stage": "check", "error": repr(e)})
            return ["mixed", *self.track_owner.values()]
        running = [e for e in items if e["status"] in _RUNNING]
        recorded = {e["track_sid"] for e in running if e["source"] == "track"}
        not_running = [
            f"{owner}:{sid}" for sid, owner in self.track_owner.items() if sid not in recorded
        ]
        # The agent's track only starts recording once it carries audio (the first reply),
        # so it can legitimately be absent here; the final check at the end covers it.
        missing = [m for m in not_running if not m.startswith("agent:")]
        if not any(e["source"] == "room_composite" for e in running):
            missing.append("mixed")
        self._on_event(
            "recording_check",
            {
                "running": [
                    {k: e[k] for k in ("label", "egress_id", "status", "track_sid")} for e in running
                ],
                "missing": missing,
                "agent_pending": [m for m in not_running if m.startswith("agent:")],
            },
        )
        return missing

    async def finish(self, timeout_s: float = 50.0, poll_s: float = 2.0) -> list[dict]:
        """Stops the mixed recording, waits for all uploads, logs the final state of each file."""
        try:
            for e in await self.list():
                if e["source"] == "room_composite" and e["status"] in _RUNNING:
                    try:
                        await self._lkapi.egress.stop_egress(
                            api.StopEgressRequest(egress_id=e["egress_id"])
                        )
                    except Exception as err:  # may already be ending
                        logger.info("stop_egress %s: %r", e["egress_id"], err)
            loop = asyncio.get_running_loop()
            deadline = loop.time() + timeout_s
            while True:
                items = await self.list()
                if all(e["status"] not in _RUNNING for e in items) or loop.time() > deadline:
                    break
                await asyncio.sleep(poll_s)
        except Exception as err:
            self._on_event("recording_error", {"stage": "finish", "error": repr(err)})
            return []

        for e in items:
            self._on_event("recording_final", e)
        complete = {e["label"] for e in items if e["status"] == "EGRESS_COMPLETE"}
        expected = {"mixed", *self.track_owner.values()}
        missing = sorted(expected - complete)
        if missing:
            self._on_event("recording_incomplete", {"missing": missing})
        return items
