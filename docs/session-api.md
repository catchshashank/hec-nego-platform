# Session API

Full schema: [openapi.json](openapi.json), or <http://localhost:8000/docs> when running.

## Participant page (no token; the session UUID is the participant's key)

| Call | When | Effect |
|---|---|---|
| `POST /v1/sessions` `{participant_id, external_ref?}` | Page opens | Creates the session (201) or returns the existing one for that participant (200). 503 when paused. |
| `GET /v1/sessions/{id}` | Reload | Current state, brief once assigned. |
| `POST /v1/sessions/{id}/begin` | Start pressed | Assigns role, agent design and values; state `briefing`. Idempotent. |
| `POST /v1/sessions/{id}/call/start` | Prep over or ready | State `in_call`; returns room name (and media token from week 2). |
| `POST /v1/sessions/{id}/call/end` | Hang-up or timer | State `ended`. |
| `POST /v1/sessions/{id}/confirm` `{outcome, price?}` | After the call | State `completed`; returns `completion_redirect_url`. |
| `POST /v1/sessions/{id}/events` `{type, client_ts?, payload}` | Any UI action | Appends to the event log. |

The brief only ever contains the participant's own value, never the agent's.

## Voice agent (header `X-Service-Token`)

| Call | Effect |
|---|---|
| `GET /v1/agent/sessions/{id}` | Roles, both values, agent design, room, call length. |
| `POST /v1/agent/sessions/{id}/turns` | One turn (see data model). 409 on a repeated `turn_index`; 422 if the role does not match the assignment. |
| `GET /v1/agent/sessions/{id}/turns` | Turns so far. |
| `POST /v1/agent/sessions/{id}/model-calls` | One STT, LLM, extractor or TTS call. |
| `POST /v1/agent/sessions/{id}/audio` `{track, uri, …}` | Registers or replaces a recorded track. |
| `POST /v1/agent/sessions/{id}/outcome` `{outcome, agreed_price?, flags}` | Agent's record of the result; ends the call if running. A mismatch with the participant's confirmation adds the `outcome_mismatch` flag. |
| `POST /v1/agent/sessions/{id}/events` | Agent-side events (barge-in, reconnect, guardrail hit). |
| `PUT /v1/agent/designs/{id}`, `GET /v1/agent/designs` | Register and list agent designs. |

## Researcher (header `X-Service-Token`)

| Call | Effect |
|---|---|
| `GET /v1/admin/exports/turns.csv` | One row per turn. |
| `GET /v1/admin/exports/sessions.csv` | One row per session. |
| `POST /v1/admin/sessions/{id}/abort?reason=` | Ends a session as `aborted`. |

Pause new sessions with `NEGO_PAUSED=true`.
