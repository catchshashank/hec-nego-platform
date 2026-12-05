"""Voice agent worker: one agent per room, browser mic -> STT -> LLM -> TTS -> browser.

Run locally:   python -m nego_agent dev
Run in prod:   python -m nego_agent start

The worker registers with LiveKit under AGENT_NAME and only joins rooms it is
explicitly dispatched to (the session service dispatches it when it creates a room).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os

from dotenv import load_dotenv
from livekit import api, rtc
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, JobProcess, cli
from livekit.agents import __version__ as agents_version
from livekit.plugins import silero

from .call_log import CallLog, prompt_hash
from .config import load_config
from .providers import build_llm, build_stt, build_tts, build_turn_detector
from .recording import RecordingMonitor
from .storage import upload_files

load_dotenv()
logger = logging.getLogger("nego-agent")

CONFIG = load_config()

# Seconds after the participant's microphone appears before checking that it is recorded.
RECORDING_CHECK_DELAY_S = 10.0


def prewarm(proc: JobProcess) -> None:
    proc.userdata["vad"] = silero.VAD.load()


# Give the shutdown step time to wait for recording uploads and push the call log.
server = AgentServer(setup_fnc=prewarm, shutdown_process_timeout=90.0)


def _room_metadata(room: rtc.Room) -> dict:
    try:
        return json.loads(room.metadata) if room.metadata else {}
    except json.JSONDecodeError:
        return {"_raw": room.metadata}


def _is_audio(pub: rtc.TrackPublication) -> bool:
    return pub.kind == rtc.TrackKind.KIND_AUDIO


@server.rtc_session(agent_name=CONFIG.agent_name)
async def entrypoint(ctx: JobContext) -> None:
    cfg = CONFIG
    await ctx.connect()
    room = ctx.room
    log = CallLog(cfg.log_dir, room.name, cfg.pricing)
    meta = _room_metadata(room)
    tasks: set[asyncio.Task] = set()

    def spawn(coro) -> None:
        t = asyncio.create_task(coro)
        tasks.add(t)
        t.add_done_callback(tasks.discard)

    log.write(
        "session_started",
        room=room.name,
        room_sid=await room.sid,
        job_id=ctx.job.id,
        metadata=meta,
        config=cfg.snapshot(),
        prompt_hash=prompt_hash(cfg.instructions),
        versions={"livekit_agents": agents_version},
    )

    # --- recording: started by LiveKit when the room was created; the agent verifies it ---
    lkapi = api.LiveKitAPI()
    monitor: RecordingMonitor | None = None
    if not meta.get("recording"):
        log.write("recording_skipped", reason="room was created without recording")
    elif cfg.require_recording_consent and not meta.get("recording_consent"):
        log.write("recording_skipped", reason="no recording consent in room metadata")
    else:
        monitor = RecordingMonitor(lkapi, room.name, lambda t, p: log.write(t, **p))

    async def delayed_check() -> None:
        await asyncio.sleep(RECORDING_CHECK_DELAY_S)
        missing = await monitor.check()
        if missing:
            logger.error("recording missing in %s: %s", room.name, missing)

    def on_audio_track(sid: str, owner: str) -> None:
        if monitor and sid not in monitor.track_owner:
            monitor.track_published(sid, owner)
            if owner == "participant":
                spawn(delayed_check())

    # --- room events -----------------------------------------------------------
    @room.on("participant_connected")
    def _on_join(p: rtc.RemoteParticipant) -> None:
        log.write("participant_joined", identity=p.identity, sid=p.sid, kind=int(p.kind))

    @room.on("participant_disconnected")
    def _on_leave(p: rtc.RemoteParticipant) -> None:
        log.write("participant_left", identity=p.identity, sid=p.sid)

    @room.on("track_published")
    def _on_remote_track(pub: rtc.RemoteTrackPublication, p: rtc.RemoteParticipant) -> None:
        log.write("track_published", owner="participant", identity=p.identity, track_sid=pub.sid, kind=int(pub.kind))
        if _is_audio(pub):
            on_audio_track(pub.sid, "participant")

    @room.on("local_track_published")
    def _on_local_track(pub: rtc.LocalTrackPublication, track: rtc.Track) -> None:
        log.write("track_published", owner="agent", track_sid=pub.sid, kind=int(pub.kind))
        if _is_audio(pub):
            on_audio_track(pub.sid, "agent")

    # The participant may have joined and published before the handlers above existed.
    for p in room.remote_participants.values():
        log.write("participant_joined", identity=p.identity, sid=p.sid, kind=int(p.kind))
        for pub in p.track_publications.values():
            log.write("track_published", owner="participant", identity=p.identity, track_sid=pub.sid, kind=int(pub.kind))
            if _is_audio(pub):
                on_audio_track(pub.sid, "participant")

    # --- voice pipeline --------------------------------------------------------------
    session = AgentSession(
        stt=build_stt(cfg.models),
        llm=build_llm(cfg.models),
        tts=build_tts(cfg.models),
        vad=ctx.proc.userdata["vad"],
        turn_handling={"turn_detection": build_turn_detector(cfg.models)},
    )

    @session.on("user_state_changed")
    def _(ev) -> None:
        log.write("user_state", old=ev.old_state, new=ev.new_state, at=ev.created_at)

    @session.on("agent_state_changed")
    def _(ev) -> None:
        log.write("agent_state", old=ev.old_state, new=ev.new_state, at=ev.created_at)

    @session.on("user_input_transcribed")
    def _(ev) -> None:
        if ev.is_final:
            log.write("transcript", text=ev.transcript, language=ev.language, at=ev.created_at)

    @session.on("conversation_item_added")
    def _(ev) -> None:
        log.turn(ev.item)

    @session.on("metrics_collected")
    def _(ev) -> None:
        log.model_call(ev.metrics)

    @session.on("agent_false_interruption")
    def _(ev) -> None:
        log.write("false_interruption", resumed=ev.resumed)

    @session.on("error")
    def _(ev) -> None:
        log.errors += 1
        log.write("error", source=type(ev.source).__name__, error=repr(ev.error))

    @session.on("close")
    def _(ev) -> None:
        log.write("session_closed", reason=str(ev.reason), error=repr(ev.error) if ev.error else None)
        ctx.shutdown(reason=str(ev.reason))

    async def finalize(reason: str = "") -> None:
        recordings = await monitor.finish() if monitor else []
        log.write("job_shutdown", reason=reason)
        log.summary(recordings=recordings, usage=session.usage)
        log.close()
        if cfg.storage.configured:
            prefix = f"{cfg.storage.prefix}/{room.name}/logs".lstrip("/")
            try:
                await upload_files(
                    cfg.storage,
                    {f"{prefix}/events.jsonl": log.events_path, f"{prefix}/summary.json": log.summary_path},
                )
            except Exception:
                logger.exception("failed to upload call log for %s", room.name)
        await lkapi.aclose()

    ctx.add_shutdown_callback(finalize)

    # record=False keeps LiveKit Cloud observability from storing audio and transcripts
    # outside our own EU bucket. Set LIVEKIT_OBSERVABILITY=true to turn it back on.
    await session.start(
        agent=Agent(instructions=cfg.instructions),
        room=room,
        record=os.environ.get("LIVEKIT_OBSERVABILITY", "false").lower() == "true",
    )
    for pub in room.local_participant.track_publications.values():
        if _is_audio(pub):
            on_audio_track(pub.sid, "agent")

    session.generate_reply(instructions=cfg.greeting)


if __name__ == "__main__":
    cli.run_app(server)
