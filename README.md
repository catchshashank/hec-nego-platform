# hec-nego-platform

Voice platform for the HEC human–AI negotiation study: a participant negotiates a price, by
speaking, with an LLM agent. One participant, one agent, one private room per session; every
session is recorded and logged.

| folder | what it is |
|---|---|
| `agent/` | LiveKit Agents (Python) voice agent: speech-to-text → LLM → text-to-speech, call log, recording checks |
| `session_service/` | FastAPI service: creates one room per participant with recording attached, dispatches the agent, issues tokens |
| `web/` | participant test page (browser microphone, speaking indicators, timer, mute, end call) |
| `infra/dev/` | local LiveKit server, Egress recorder, Redis and S3 stand-in (Docker Compose) |
| `tools/` | simulated participant, bucket helpers |
| `docs/` | design notes; start with [docs/voice-loop.md](docs/voice-loop.md) |

Quick start, data layout, call-log format and the EU data-residency checklist are in
[docs/voice-loop.md](docs/voice-loop.md). Settings are documented in [.env.example](.env.example).
