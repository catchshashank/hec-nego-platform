# Voice loop (week 2): talking agent with recording and call logs

This is the first working slice of the platform: a participant opens a web page, speaks into
their microphone, and an LLM agent answers by voice in a private LiveKit room. Every session
is recorded to EU object storage (participant track, agent track, mixed file) and every call
is logged (turns, timings, and each speech-to-text, LLM and text-to-speech call).

## How the pieces fit

```
participant page (web/public)
   │  POST /v1/sessions/{id}/call/start
   ▼
session service (services/session)  ── creates room nego-<session id> with recording attached,
   │                                     dispatches the agent, returns media_url + media_token
   ▼
LiveKit server ◄──── WebRTC audio ────► voice agent worker (agent/src/nego_agent/worker.py)
   │                                     fetches the assignment, builds the prompt,
   │                                     mic → STT → LLM → TTS, writes the call log,
   │                                     checks the recordings
   ▼
LiveKit Egress ──► EU S3 bucket: sessions/<session id>/*.ogg
agent ───────────► EU S3 bucket: sessions/<session id>/logs/{events.jsonl, summary.json}
agent ───────────► session service: turns, model calls, audio tracks (at the end of the call)
```

The parts talk only through LiveKit and the session API (docs/session-api.md), as the build
plan asks, so the page or the hosting can be replaced without touching the agent.

| file | what it does |
|---|---|
| `services/session/app/media.py` | room creation with recording, agent dispatch, participant token |
| `agent/src/nego_agent/worker.py` | LiveKit worker entrypoint |
| `agent/src/nego_agent/voice_config.py`, `providers.py` | settings and the STT / LLM / TTS / turn-detector choice |
| `agent/src/nego_agent/call_log.py` | the call log |
| `agent/src/nego_agent/recording.py` | recording checks |
| `agent/src/nego_agent/session_report.py` | call log → turns, model calls and audio for the session service |
| `web/public/app.js` | joins the room from the call screen (mute, speaking indicators) |

## What is stored per session

```
sessions/<session id>/
  participant-<track id>.ogg            participant microphone (Opus, 48 kHz)
  agent-<job id>-<track id>.ogg         agent voice
  mixed-<time>.ogg                       both voices mixed
  EG_*.json                              egress manifests (LiveKit's own record of each file)
  logs/events.jsonl                      the call log, one JSON event per line
  logs/summary.json                      totals, per-model usage and cost, final state of each recording
```

The session service also gets the three files through `POST /v1/agent/sessions/{id}/audio`, so
they appear in `sessions.csv` (`audio_participant`, `audio_agent`, `audio_mixed`).

**Recording.** `POST /v1/sessions/{id}/call/start` creates the room with recording attached, so
LiveKit starts writing each track the moment it is published. Nothing depends on the agent
starting quickly. Consent to recording is collected in Qualtrics before the participant arrives.

**Recording checks.** The agent checks 10 seconds after the participant's microphone appears that
the participant track and the mixed file are being recorded (`recording_check`). At the end it
stops the mixed file, waits for all uploads and logs the final state of every file
(`recording_final`). If any of participant, agent or mixed did not complete, it writes
`recording_incomplete` and posts a `recording_incomplete` event to the session service, so the
session can be flagged and excluded.

**Recording clock.** Turn `start_ms` / `end_ms` sent to the session service are measured from the
start of the mixed file, as LiveKit reports it (`started_at_ns`), so they line up with the audio.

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
# 1. Postgres, session service, MinIO, the page, LiveKit server, Egress, Redis
cp infra/.env.example infra/.env
docker compose -f infra/docker-compose.yml up --build -d

# 2. Python environment for the agent, the bucket, and the agent designs
python -m venv .venv && source .venv/bin/activate
pip install -e "agent[dev]"
python tools/create_dev_bucket.py
python agent/scripts/register_designs.py

# 3. Agent settings: copy and add DEEPGRAM_API_KEY and OPENAI_API_KEY
cp agent/.env.example agent/.env
cd agent && python -m nego_agent dev

# 4. Open http://localhost:8080/?pid=test-01, press Start, then start the call. Use a headset.
```

Without a browser, `python tools/sim_participant.py --pid sim-01 --wav some_speech.wav` goes through
the same API and plays a WAV file as the microphone. `python tools/list_recordings.py` lists what is
in the bucket per session (it reads the `S3_*` settings from the environment or a `.env`).

Tests: `cd agent && pytest` and `cd services/session && pytest`.

## Keeping data in the EU

Each layer is set separately; none of these are on by default.

| layer | setting |
|---|---|
| LiveKit Cloud | create the project in the EU (Frankfurt) data region (cannot be changed later); deploy agents with `--region eu-central`; accept the DPA. Or self-host LiveKit in an EU cloud. |
| LiveKit observability | `LIVEKIT_OBSERVABILITY=false` (default here), so LiveKit Cloud does not keep its own copy of audio and transcripts |
| Recordings and logs | an EU bucket (`NEGO_S3_REGION` for recordings, `S3_REGION` for the agent's logs, e.g. `eu-central-1`), encrypted at rest |
| Speech-to-text | Deepgram EU endpoint: `STT_BASE_URL=https://api.eu.deepgram.com/v1/listen` |
| LLM and TTS | OpenAI EU data residency needs an EU-region OpenAI project; then `LLM_BASE_URL` and `TTS_BASE_URL` set to `https://eu.api.openai.com/v1` |
| End-of-turn detection | `TURN_DETECTOR=local` runs the small model on the worker, so no audio goes to LiveKit's inference service |
| Participant page | the LiveKit browser library is served from our own host (`web/public/vendor/`), not a public CDN |

The EU endpoints above should be confirmed with each vendor when the accounts and DPAs are set up.

## Tested so far

On a local stack (LiveKit server 1.13, Egress, an S3 stand-in) with simulated participants and with
the participant page in headless Chromium using a fake microphone:

- the page goes through start, brief, call (connects, mute, end) and confirm; `call/start` creates the
  room with recording, dispatches the agent and returns the token
- the agent fetches the assignment and builds the prompt from the design (role and private value)
- all three files recorded and uploaded, the call log uploaded next to them, and the three tracks
  registered with the session service (`sessions.csv` shows them); turns posted from a test call log
  were accepted by the turn API, numbered from 1 with offers extracted
- one and two sessions at once record fully. With five at once, the single local recorder ran out
  of capacity and some files failed; the agent flagged each of those sessions. Production needs
  enough Egress capacity (LiveKit Cloud scales it; self-hosted needs more Egress instances), and the
  50-session load test in week 6 should confirm it.

Not yet tested: a real conversation, because that needs Deepgram and OpenAI keys. Speech-to-text,
LLM and TTS are wired and fail cleanly without keys (each failure is logged as an `error` event).

## Known gaps and next steps

- Turns and model calls are posted when the call ends, once the recording start time is known. If
  the worker crashes mid-call they are lost from the session service (the call log on the worker
  still has them until it is uploaded).
- Word timings (`words`) are not sent yet; Deepgram returns them, but they need to be carried
  through from the speech-to-text stream.
- The agent does not post an outcome yet (deal, price, agreement turn); that comes with the
  negotiation logic (price policy and guardrails).
- After a page reload the participant rejoins the same room, but the agent restarts the
  conversation from scratch; the old conversation is not carried over.
- `PRODUCT_INFO_FILE` (the case text in the prompt) is a placeholder until the case file exists.
- Background-noise removal relies on the browser's built-in echo cancellation and noise suppression;
  LiveKit's own noise-cancellation model is only available on LiveKit Cloud.
- The mixed file uses LiveKit's room-composite recorder, which runs a headless browser per session.
  If that proves costly under load, the mixed file can be built after the call from the two track
  files and their start times instead.
