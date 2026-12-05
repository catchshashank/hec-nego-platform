"""LiveKit Agents worker: one agent per room, browser mic -> STT -> LLM -> TTS -> browser.

Run locally:   python -m nego_agent dev       (from agent/, with the voice extra installed)
Run in prod:   python -m nego_agent start

Flow per session:
  1. The session service creates room nego-<session id> with recording attached and
     dispatches this worker (AGENT_NAME) into it.
  2. The worker reads the session id from the room name, fetches the assignment (roles,
     values, agent design) and builds the system prompt (prompts.system_prompt).
  3. The cascaded pipeline runs with turn detection and barge-in from the framework.
     Every turn and model call goes to the call log as it happens.
  4. At the end: the worker waits for the recordings to finish, then posts the turns
     (numbered from 1, on the recording clock), model calls and the three audio tracks to
     the session service, and uploads the call log next to the audio.

Without NEGO_SESSION_URL the worker runs standalone with a placeholder persona and posts
nothing (useful for trying the voice loop on its own).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time

from dotenv import load_dotenv
from livekit import api, rtc
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, JobProcess, cli
from livekit.agents import __version__ as agents_version
from livekit.plugins import silero

from . import session_report
from .call_log import CallLog, prompt_hash
from .prompts import system_prompt
from .session_client import SessionClient
from .voice_config import load_config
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


ROOM_PREFIX = "nego-"


def session_id_from_room(room_name: str) -> str:
    if not room_name.startswith(ROOM_PREFIX):
        raise ValueError(f"unexpected room name {room_name!r}")
    return room_name[len(ROOM_PREFIX):]


def _session_client() -> SessionClient | None:
    url = os.environ.get("NEGO_SESSION_URL", "").strip()
    if not url:
        return None
    return SessionClient(url, os.environ.get("NEGO_SERVICE_TOKEN", "dev-service-token"))


def instructions_for(assignment: dict | None, default: str, product_info: str) -> str:
    """The negotiation prompt for this session, or the placeholder persona when standalone."""
    if not assignment:
        return default
    role = assignment["agent_role"]
    limit = assignment["buyer_value"] if role == "buyer" else assignment["seller_cost"]
    return system_prompt(role, limit, product_info)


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

    client = _session_client()
    session_id: str | None = None
    assignment: dict | None = None
    if client:
        session_id = session_id_from_room(room.name)
        assignment = await asyncio.to_thread(client.get_session, session_id)
    instructions = instructions_for(assignment, cfg.instructions, cfg.product_info)

    log.write(
        "session_started",
        room=room.name,
        room_sid=await room.sid,
        job_id=ctx.job.id,
        session_id=session_id,
        assignment=assignment,
        metadata=meta,
        config=cfg.snapshot(),
        instructions=instructions,
        prompt_hash=prompt_hash(instructions),
        versions={"livekit_agents": agents_version},
    )
    started_s = time.time()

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
        if client and assignment:
            await report_to_session_service(client, session_id, assignment, log, recordings, started_s)
        log.close()
        if cfg.storage.configured:
            folder = session_id or room.name  # next to the audio: <prefix>/<session id>/
            prefix = f"{cfg.storage.prefix}/{folder}/logs".lstrip("/")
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
        agent=Agent(instructions=instructions),
        room=room,
        record=os.environ.get("LIVEKIT_OBSERVABILITY", "false").lower() == "true",
    )
    for pub in room.local_participant.track_publications.values():
        if _is_audio(pub):
            on_audio_track(pub.sid, "agent")

    opening = cfg.greeting if not assignment else "Open the call now, as your instructions describe."
    session.generate_reply(instructions=opening)


async def report_to_session_service(client, session_id, assignment, log, recordings, started_s) -> None:
    """Posts turns, model calls and audio tracks. Each failure is logged and the rest still go."""
    origin = session_report.recording_origin_s(recordings, fallback_s=started_s)
    turns = session_report.build_turns(
        log.turn_records, origin, assignment["human_role"], assignment["agent_role"]
    )
    posts = (
        [(client.add_turn, t) for t in turns]
        + [(client.add_model_call, c) for c in session_report.build_model_calls(log.model_call_records)]
    )
    for fn, body in posts:
        try:
            await asyncio.to_thread(fn, session_id, body)
        except Exception as e:
            log.write("report_error", call=fn.__name__, error=repr(e))
    for a in session_report.build_audio(recordings, CONFIG.storage.bucket):
        try:
            await asyncio.to_thread(client.add_audio, session_id, a.pop("track"), a.pop("uri"), **a)
        except Exception as e:
            log.write("report_error", call="add_audio", error=repr(e))
    missing = [e for e in recordings if e.get("status") != "EGRESS_COMPLETE"]
    if missing or not recordings:
        try:
            await asyncio.to_thread(
                client.add_event, session_id, "recording_incomplete",
                failed=[{k: e.get(k) for k in ("label", "status", "error")} for e in missing],
            )
        except Exception as e:
            log.write("report_error", call="add_event", error=repr(e))
    log.write("reported", turns=len(turns), recording_origin_s=origin)


if __name__ == "__main__":
    cli.run_app(server)
