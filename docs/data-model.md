# Data model and codebook

Tables are defined in [`services/session/app/models.py`](../services/session/app/models.py).
**Frozen** marks research-critical fields: once data collection starts, do not rename them
or change their meaning.

## Study 1 exports (frozen)

The platform exports the same three files the Study 1 pipeline (`nego-transcribe`) produces,
with identical columns and value formats, checked against the Study 1 files on 2026-12-06:

| Platform export | Study 1 file it replaces | Read by |
|---|---|---|
| `GET /v1/admin/exports/turns.csv` | `data/04_final/turns.csv` | step6_export (emotion, Di Stasi, Heddaya), step8_goemotions, build_study1_files, Heddaya replication, emotion analysis |
| `GET /v1/admin/exports/words.csv` | `data/04_final/words.csv` | step6_export (Di Stasi pauses) |
| `GET /v1/admin/exports/conversations.csv` | `registry/conversations.csv` | replications, emotion analysis, concession models |
| `GET /v1/admin/exports/study1.zip` | all three, in that folder layout | unzip over a copy of nego-transcribe, then run step 6 onwards |

`services/session/scripts/simulate_study1_bundle.py` writes a bundle from simulated sessions;
step6_export.py ran on it unchanged (emotion, Di Stasi turns and measures, Heddaya JSON, offers).

### Turn rule

As in Study 1, a turn is everything one speaker says until the other starts. The agent logs
raw turns (one per STT segment or agent reply); the export merges consecutive raw turns by
the same role and lists them in `source_turns`. `turn_idx` is renumbered from 1.

### turns.csv

| Column | Format | Meaning |
|---|---|---|
| conversation_id | text | The session id (Study 1: `EN06__b1-alia`) |
| turn_idx | int, from 1 | Speaker-change turn number |
| role | buyer / seller | Who spoke |
| study_id | text | Negotiator id. Human: participant id. Agent: `AI-<design id>` (Study 1: `B-3`, `S-25`) |
| start_s, end_s | seconds, 2 dp | From call start, on the recording clock |
| duration_s | seconds, 2 dp | end_s − start_s |
| text | text | Transcript (human: STT; agent: text sent to TTS) |
| offer_value | float (`215000.0`) or empty | Last real offer in the turn, in currency units |
| offer_value_auto | text | Every number the extractor saw, comma-separated |
| heddaya_acts | codes, comma-separated | n new offer, r repeat offer, p push, c comparison, a allowance, e end |
| heddaya_numeric | text | Offer as coded (Study 1 coded in thousands: set `NEGO_HEDDAYA_NUMERIC_DIVISOR=1000` for a case priced like that) |
| offer_type | text, `; `-separated | opening offer, counteroffer, repeat offer, acceptance |
| agreement | True / False | Turn containing the acceptance (the agent's `agreement_turn`) |
| short_turn | True / False | duration_s ≤ 1.0 (`NEGO_SHORT_TURN_S`; Di Stasi backchannel cutoff) |
| edited | True / False | Text corrected by a reviewer |
| source_turns | ints, comma-separated | Raw turn numbers merged into this turn |
| reviewer | text | Reviewer, if any |

### words.csv

`conversation_id, word, start, end, score, turn_idx, role, edited_turn`: one row per word,
times in seconds (3 dp) on the same clock, `turn_idx` of the merged turn, `score` the STT
confidence. The agent sends word timings with each turn (STT word timestamps for the human,
TTS alignment for the agent).

### conversations.csv

| Column | Platform value |
|---|---|
| conversation_id | Session id |
| session | Study id (Study 1: EN06, EN10, remote) |
| master_file_id | URI of the mixed recording |
| second_file_id, match_score | Empty: one room, one recording, nothing to match |
| buyer_study_id, seller_study_id | As in turns.csv |
| pair_confidence | `high` |
| notes | Session flags |
| deal | `deal` / `no deal` (empty if aborted) |
| agreed_price | Agent's record, written without decimals when whole (`225000`) |
| agreement_turn | turn_idx of the agreement turn in turns.csv |
| survey_buyer, survey_seller | `Yes <price>` or `No`: the human's on-screen confirmation for their role, the agent's record for the agent's role |
| deal_check | `ok`, `no survey`, or what differs (`buyer survey price 145`) |

Prices: Study 1 offers are in euros (150k–350k) and the concession scripts divide by 1000.
Keep offer values in the case's real currency units so those scripts work unchanged.

## Platform-only exports

- `turns_raw.csv`: raw turns before merging, with `speaker` (human/agent), `interrupted`
  (barge-in), `stt_confidence` and word counts, which the Study 1 layout has no columns for.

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
| agreement_turn | Raw turn number of the acceptance, as the agent logged it |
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
