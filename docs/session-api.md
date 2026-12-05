# Session API

Full schema: [openapi.json](openapi.json), or <http://localhost:8000/docs> when running.

## Participant page (no token; the session UUID is the participant's key)

| Call | When | Effect |
|---|---|---|
| `POST /v1/sessions` `{participant_id, external_ref?}` | Page opens | Creates the session (201) or returns the existing one for that participant (200). 503 when paused. |
| `GET /v1/sessions/{id}` | Reload | Current state, brief once assigned. |
| `POST /v1/sessions/{id}/begin` | Start pressed | Assigns role, agent design and values; state `briefing`. Idempotent. |
| `POST /v1/sessions/{id}/call/start` | Prep over or ready | State `in_call`. Creates the LiveKit room with recording attached (or brings the agent back on a rejoin), dispatches the agent, returns `room_name`, `media_url` and `media_token`. Without `NEGO_LIVEKIT_URL` it returns no token (voice off). |
| `POST /v1/sessions/{id}/call/end` | Hang-up or timer | State `ended`. |
| `POST /v1/sessions/{id}/confirm` `{outcome, price?}` | After the call | State `completed`; returns `completion_redirect_url`. |
| `POST /v1/sessions/{id}/events` `{type, client_ts?, payload}` | Any UI action | Appends to the event log. |

The brief only ever contains the participant's own value, never the agent's.

## Voice agent (header `X-Service-Token`)

| Call | Effect |
|---|---|
| `GET /v1/agent/sessions/{id}` | Roles, both values, agent design, room, call length. |
| `POST /v1/agent/sessions/{id}/turns` | One raw turn: `turn_index` (from 1), speaker, role, start/end ms, text, `offer_value`, `offer_value_auto`, `heddaya_acts`, `offer_type`, `interrupted`, `stt_confidence` and `words` (word, start_ms, end_ms, score). 409 on a repeated `turn_index`; 422 if the role does not match the assignment. |
| `GET /v1/agent/sessions/{id}/turns` | Turns so far. |
| `POST /v1/agent/sessions/{id}/model-calls` | One STT, LLM, extractor or TTS call. |
| `POST /v1/agent/sessions/{id}/audio` `{track, uri, …}` | Registers or replaces a recorded track. |
| `POST /v1/agent/sessions/{id}/outcome` `{outcome, agreed_price?, agreement_turn?, flags}` | Agent's record of the result; ends the call if running. A mismatch with the participant's confirmation adds the `outcome_mismatch` flag. |
| `POST /v1/agent/sessions/{id}/events` | Agent-side events (barge-in, reconnect, guardrail hit). |
| `PUT /v1/agent/designs/{id}`, `GET /v1/agent/designs` | Register and list agent designs. |

## Researcher (header `X-Service-Token`)

| Call | Effect |
|---|---|
| `GET /v1/admin/exports/study1.zip` | Study 1 bundle: `data/04_final/turns.csv`, `data/04_final/words.csv`, `registry/conversations.csv` |
| `GET /v1/admin/exports/turns.csv`, `words.csv`, `conversations.csv` | The same files one at a time (Study 1 layout) |
| `GET /v1/admin/exports/turns_raw.csv` | Raw turns before merging, with platform-only fields |
| `GET /v1/admin/exports/sessions.csv` | One row per session: assignment, timing, outcomes, audio |
| `POST /v1/admin/sessions/{id}/abort?reason=` | Ends a session as `aborted`. |

Pause new sessions with `NEGO_PAUSED=true`.
