# Voice loop (week 2): talking agent with recording and call logs

This is the first working slice of the platform: a participant opens a web page, speaks into
their microphone, and an LLM agent answers by voice in a private LiveKit room. Every session
is recorded to EU object storage (participant track, agent track, mixed file) and every call
is logged (turns, timings, and each speech-to-text, LLM and text-to-speech call).

## How the pieces fit

```
browser (web/index.html)
   │  POST /api/sessions {participant_id, recording_consent}
   ▼
session service (session_service/)  ── creates room "sess-<id>" with recording attached,
   │                                    dispatches the agent, returns a LiveKit token
   ▼
LiveKit server ◄──── WebRTC audio ────► agent worker (agent/)
   │                                     mic → STT → LLM → TTS → speaker
   │                                     writes the call log, checks the recordings
   ▼
LiveKit Egress ──► EU S3 bucket: sessions/<room>/audio/*.ogg
agent ───────────► EU S3 bucket: sessions/<room>/logs/{events.jsonl, summary.json}
```

The three parts only talk through LiveKit and one HTTP endpoint, as the build plan asks, so
the page or the hosting can be replaced without touching the agent.

## What is stored per session

```
sessions/sess-<id>/
  audio/
    p-<participant id>-<track id>.ogg     participant microphone (Opus, 48 kHz)
    agent-<job id>-<track id>.ogg         agent voice
    mixed-<time>.ogg                       both voices mixed
    EG_*.json                              egress manifests (LiveKit's own record of each file)
  logs/
    events.jsonl                           the call log, one JSON event per line
    summary.json                           totals, per-model usage and cost, final state of each recording
```

**Recording.** The session service attaches recording to the room when it creates it
(`session_service/session_service/recording.py`), so LiveKit starts writing each track the moment
it is published. Nothing depends on the agent starting quickly. No room is created without
recording consent.

**Recording checks.** The agent checks 10 seconds after the participant's microphone appears that
the participant track and the mixed file are being recorded (`recording_check`). At the end it
stops the mixed file, waits for all uploads and logs the final state of every file
(`recording_final`). If any of participant, agent or mixed did not complete, it writes
`recording_incomplete`, so the session can be flagged and excluded.

**Lining tracks up.** Every file has a server start and end time in nanoseconds (`started_at_ns`,
`ended_at_ns` in `recording_final` and `summary.json`). Turns carry `start` and `end` in unix
seconds on the agent's clock.

## The call log

`events.jsonl` holds one object per line with `ts` (unix seconds) and `type`:

| type | what it records |
|---|---|
| `session_started` | room, job, room metadata, full config snapshot (models, voice, prompt), prompt hash, library versions |
| `participant_joined` / `participant_left` | who and when |
| `track_published` | each audio track and its owner |
| `user_state` / `agent_state` | speaking, listening, thinking changes |
| `transcript` | each final user transcript |
| `turn` | one turn: speaker, text, interrupted, start and end of speech, per-turn latencies (end of turn delay, transcription delay, LLM first token, TTS first byte) |
| `model_call` | one STT, LLM, TTS or end-of-turn call: provider, model, latency (`ttft`, `ttfb`, `duration`), usage (tokens, audio seconds, characters), estimated `cost` |
| `false_interruption` | the participant made a noise but did not take the turn |
| `error` | any provider error, with source |
| `recording_check`, `recording_final`, `recording_incomplete`, `recording_error` | recording status |
| `session_closed`, `job_shutdown` | why and when the session ended |

Costs are computed only when `PRICING_FILE` points to a rates file (see
`agent/pricing.example.json`). Rates are left at 0 there on purpose: fill them in from each
provider's current price page.

## Run it locally

Needs Docker, Python 3.11+ and API keys for Deepgram and OpenAI.

```bash
# 1. Local LiveKit server, recorder (Egress), Redis and an S3 stand-in (SeaweedFS)
docker compose -f infra/dev/docker-compose.yml up -d

# 2. Python environment
python -m venv .venv && source .venv/bin/activate
pip install -e "agent[dev]" -e session_service
python tools/create_dev_bucket.py

# 3. Settings: copy and add DEEPGRAM_API_KEY and OPENAI_API_KEY
cp .env.example .env

# 4. Session service (serves the test page too) and the agent, in two terminals
uvicorn session_service.app:app --port 8000
cd agent && python -m nego_agent dev

# 5. Open http://localhost:8000/?PROLIFIC_PID=test-01, tick consent, Start call. Use a headset.
```

Without a browser, `python tools/sim_participant.py --pid sim-01 --wav some_speech.wav` joins a
session and plays a WAV file as the microphone. `python tools/list_recordings.py` lists what is
in the bucket for each session.

Unit tests: `cd agent && pytest`.

## Keeping data in the EU

Each layer is set separately; none of these are on by default.

| layer | setting |
|---|---|
| LiveKit Cloud | create the project in the EU (Frankfurt) data region (cannot be changed later); deploy agents with `--region eu-central`; accept the DPA. Or self-host LiveKit in an EU cloud. |
| LiveKit observability | `LIVEKIT_OBSERVABILITY=false` (default here), so LiveKit Cloud does not keep its own copy of audio and transcripts |
| Recordings and logs | an EU bucket (`S3_REGION`, e.g. `eu-central-1`), encrypted at rest |
| Speech-to-text | Deepgram EU endpoint: `STT_BASE_URL=https://api.eu.deepgram.com/v1/listen` |
| LLM and TTS | OpenAI EU data residency needs an EU-region OpenAI project; then `LLM_BASE_URL` and `TTS_BASE_URL` set to `https://eu.api.openai.com/v1` |
| End-of-turn detection | `TURN_DETECTOR=local` runs the small model on the worker, so no audio goes to LiveKit's inference service |
| Browser page | the LiveKit browser library is served from our own host (`web/vendor/`), not a public CDN |

The EU endpoints above should be confirmed with each vendor when the accounts and DPAs are set up.

## Tested so far

On a local stack (LiveKit server 1.13, Egress, SeaweedFS) with simulated participants and with the
web page in headless Chromium using a fake microphone:

- room creation, consent rule, agent dispatch, rejoin, and the web page connecting: working
- all three files recorded and uploaded for single sessions and for two at once, with the call log
  and summary uploaded next to them
- with five sessions at once, the single local recorder ran out of capacity and some files failed;
  the agent flagged each of those sessions with `recording_incomplete`. Production needs enough
  Egress capacity (LiveKit Cloud scales it; self-hosted needs more Egress instances), and the
  50-session load test in week 6 should confirm it.

Not yet tested: a real conversation, because that needs Deepgram and OpenAI keys. Speech-to-text,
LLM and TTS are wired and fail cleanly without keys (each failure is logged as an `error` event).

## Known gaps and next steps

- Sessions are kept in memory in the session service; Postgres comes with the full session service.
- The agent's persona is a placeholder; the negotiation brief, role and private value come with the
  agent design registry (week 3–4).
- Background-noise removal relies on the browser's built-in echo cancellation and noise suppression;
  LiveKit's own noise-cancellation model is only available on LiveKit Cloud.
- The mixed file uses LiveKit's room-composite recorder, which runs a headless browser per session.
  If that proves costly under load, the mixed file can be built after the call from the two track
  files and their start times instead.
