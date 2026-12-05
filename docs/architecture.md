# Architecture

```
Qualtrics (consent, sign-up)
   │ redirect ?pid=…
   ▼
Participant page (web/) ──HTTP──▶ Session service (services/session) ──▶ Postgres
   │ WebRTC audio                       ▲ HTTP + service token
   ▼                                    │
LiveKit room nego-<session id> ◀──── Voice agent worker (agent/)
   │ track recording                         STT → LLM → guardrails → TTS
   ▼
EU S3 object storage: sessions/<id>/{participant,agent,mixed}.ogg
```

- **One person, one agent, one room.** The room name is `nego-<session id>`; the agent
  reads the session id from it and fetches its assignment from the session service.
- **Assignment lives in the session service**, not in the browser or the agent, so the
  draw is recorded with its seed and balanced across sessions.
- **The agent writes all research data** (turns, model calls, audio files, its outcome)
  through the agent endpoints. The page only moves the session through its states and
  logs UI events.
- **Session states:** `created → briefing → in_call → ended → completed`, or `aborted`
  from any state by a researcher.

Stack (build plan defaults): LiveKit Agents (Python) with LiveKit media server, Pipecat
as fallback; cascaded STT → LLM → TTS; FastAPI; Postgres; EU S3-compatible storage;
Docker; EU hosting.
