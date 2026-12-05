# Data model and codebook

Tables are defined in [`services/session/app/models.py`](../services/session/app/models.py).
**Frozen** marks research-critical fields: once data collection starts, do not rename them
or change their meaning.

> **To confirm:** the turn layout follows the build plan's description of the Study 1
> schema (session, speaker, role, start, end, text, offer value, act labels). The exact
> Study 1 column names and units have not been checked against a real Study 1 export
> yet. Rename the columns in `app/export.py` if the Heddaya, Di Stasi or emotion
> pipelines expect different headers; the database columns can stay as they are.

## turns (frozen) · export `turns.csv`

One row per speaking turn, in speaking order.

| Export column | Type | Meaning |
|---|---|---|
| study_id | text | Study the session belongs to |
| session_id | uuid | Session |
| participant_id | text | Pseudonymous participant ID from Qualtrics/Prolific |
| agent_design_id | text | Agent design used in this session |
| human_role | buyer/seller | Role the human played |
| turn_index | int | 0-based position in the conversation |
| speaker | human/agent | Who spoke |
| role | buyer/seller | Role of the speaker |
| start_s, end_s | float, s | Start and end of the turn, seconds from call start, on the recording clock (stored as ms) |
| duration_s | float, s | end_s − start_s |
| text | text | Transcript (human: STT; agent: the text sent to TTS) |
| offer_value | number or empty | Price stated in this turn, from the price extractor |
| act_labels | `;`-separated | Negotiation act labels (filled by the Heddaya pipeline or the agent) |
| interrupted | 0/1 | Turn was cut off by the other side (barge-in) |
| stt_confidence | 0–1 or empty | STT confidence for human turns |

## sessions (assignment fields frozen) · export `sessions.csv`

| Column | Meaning |
|---|---|
| state | created, briefing, in_call, ended, completed, aborted |
| human_role, agent_role | Randomised at Start; cells balanced as sessions fill |
| agent_design_id | Drawn least-used-first until each design reaches its quota |
| buyer_value | Buyer's walk-away price (most they can pay), uniform 100–200 by default |
| seller_cost | Seller's walk-away price (least they can accept), uniform 50–150 by default |
| zone_size | buyer_value − seller_cost; negative means no bargaining zone |
| assignment_seed | Seed that reproduces role, design and value draws |
| created_at, call_started_at, call_ended_at | Server timestamps (UTC) |
| call_duration_s | Call length in seconds |
| outcome, agreed_price | The agent's record (deal, no_deal, aborted) |
| participant_outcome, participant_price | What the participant confirmed on screen |
| n_turns | Number of turns logged |
| audio_participant, audio_agent, audio_mixed | Storage URIs of the three tracks |
| flags | `;`-separated, e.g. `outcome_mismatch`, `missing_track:agent` |

## events

Append-only log: `session_id, ts (server), client_ts, source (web/agent/service), type, payload`.
Event types so far: `session_created`, `session_rejoined`, `assigned`, `call_started`,
`call_rejoined`, `call_ended`, `outcome_recorded`, `outcome_confirmed`, `audio_registered`,
`aborted`, `page_view`. The agent adds `barge_in`, `guardrail_hit`, `reconnect`.

## model_calls

One row per STT, LLM, extractor or TTS call: `kind, provider, model, model_version, params,
latency_ms, input_tokens, output_tokens, audio_seconds, cost_usd, guardrail_flags, error`,
linked to the session and turn.

## audio_files

One row per track per session: `track (participant/agent/mixed), uri, format, duration_ms, sha256`.
Storage layout: `s3://<bucket>/sessions/<session_id>/<track>.<format>`, encrypted, EU region.

## agent_designs

`id, agent_role, version, prompt_hash, llm_model, voice_id, config, quota, uses, active`.
A design used in a session is never edited; publish a new id instead.

## Migrations

The service creates tables on start, which is fine until the pilot. Before real data,
add Alembic and generate the first migration from these models.
