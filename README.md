# HEC human–AI negotiation platform

A research platform at HEC on which a person negotiates a price **by voice** with an
LLM agent. Every session is one human and one AI in a private audio room. The call is
recorded on separate tracks, and every turn is logged in the same data layout as Study 1, so
the existing analysis scripts can read the exports.

Target: a working, piloted platform by **31 January 2027**, with a soft launch of about 40
Prolific participants in the last week of January.

## The study

- **Two cells.** Human buyer vs AI seller, and AI buyer vs human seller. The participant's role
  is assigned at random and balanced across sessions. AI–AI negotiations run only offline, for
  testing.
- **Random bargaining zone.** The buyer's value and the seller's cost are drawn at random for
  each session (placeholder case: buyer 100–200, seller 50–150 thousand euros), so a deal is
  sometimes impossible. The draw is stored with its seed.
- **Zero-shot agent first.** The first agent is a zero-shot LLM agent, following a published
  agent-to-agent negotiation setup, with a separate price check on everything it says. Other
  training methods (few-shot, imitation, fine-tuning, RL) are a separate research track.
- **Recordings and timing are the main data.** The platform stays plain: assign a role, show
  the brief, negotiate, record. Analysis happens downstream.

## How a session runs

1. Consent and sign-up happen in **Qualtrics**. Its end-of-survey redirect opens the platform
   with the participant's ID: `https://<host>/?pid=<id>&ref=<ResponseID>`.
2. The participant presses **Start** and is made the buyer or the seller; the AI takes the
   other role.
3. They read their brief for about **5 minutes**, then the call starts.
4. They **negotiate by voice** with the agent for up to 15 minutes. Recording runs the whole
   time: participant track, agent track and a mixed file, stored in an EU bucket.
5. They confirm the agreed price (or no deal) and are sent back to Qualtrics.

## Parts

| Folder | What it is |
|---|---|
| [`services/session/`](services/session/) | **Session service** (FastAPI + Postgres): sessions, role and value assignment, LiveKit room creation with recording, turns, model calls, audio files, and CSV exports in the Study 1 layout (turns, words, conversations) |
| [`agent/`](agent/) | **Voice agent**: a LiveKit Agents worker (speech-to-text → LLM → text-to-speech) and the **zero-shot price agent** (rule-based price policy, price extractor, leak guard, offline self-play) |
| [`web/`](web/) | **Participant page** (plain HTML/JS): start, brief, call, confirm. Replaceable |
| [`infra/`](infra/) | Docker Compose for local development: Postgres, MinIO (S3 stand-in), LiveKit server, Egress, Redis, the session service and the page |
| [`tools/`](tools/) | Dev helpers: create the local bucket, simulate a participant from a WAV file, list recordings |
| [`docs/`](docs/) | [Architecture](docs/architecture.md), [session API](docs/session-api.md), [data model and codebook](docs/data-model.md), [voice loop](docs/voice-loop.md), OpenAPI file |

The parts talk only through LiveKit and the documented [session API](docs/session-api.md), so
the page or the hosting can be rebuilt by a contractor without touching the agent or the data
model.

### The price agent in one paragraph

Each turn, a code **extractor** reads the counterpart's offer, a rule-based **price policy**
decides the move (open, concede on a Boulware curve, hold, accept, or end with no deal at the
time limit), the **LLM** only puts that move into words, and a **guard** checks the draft
before it is spoken. By default the LLM is never told the agent's private value, so it cannot
reveal it. Drafts that state the value, an unauthorised price or "bottom line" wording are
sent back (2 retries), then replaced by a fixed safe sentence. In 200-run offline self-play
against a deliberately leaky LLM and a scripted prober, there were 0 leaks and 0 price
crossings. Details in [agent/README.md](agent/README.md).

## Run it locally

Needs Docker, Python 3.11+ and the API keys below.

```bash
# 1. Postgres, session service, MinIO, the page, LiveKit server, Egress, Redis
cp infra/.env.example infra/.env
docker compose -f infra/docker-compose.yml --env-file infra/.env up --build -d

# 2. Python environment for the agent, the local bucket and the agent designs
python -m venv .venv && source .venv/bin/activate
pip install -e "agent[dev]"
python tools/create_dev_bucket.py
python agent/scripts/register_designs.py --token <NEGO_SERVICE_TOKEN from infra/.env>

# 3. Agent settings: copy and add your API keys
cp agent/.env.example agent/.env
cd agent && python -m nego_agent dev

# 4. Open http://localhost:8080/?pid=test-01, press Start, then start the call. Use a headset.
```

Session API docs: <http://localhost:8000/docs>. Without a browser,
`python tools/sim_participant.py --pid sim-01 --wav some_speech.wav` plays a WAV file as the
microphone, and `python tools/list_recordings.py` lists what was recorded per session.

### API keys

| Key | Used for | Where |
|---|---|---|
| `DEEPGRAM_API_KEY` | Speech-to-text (Nova-3, EU endpoint) | `agent/.env` |
| `OPENAI_API_KEY` | LLM (GPT-4.1) and text-to-speech in the voice loop (EU endpoint; needs an EU-region OpenAI project) | `agent/.env` |
| `ANTHROPIC_API_KEY` | Claude for the price agent's wording and for offline self-play (`--llm anthropic`); install with `pip install -e "agent[anthropic]"` | environment |

LiveKit and storage need no keys locally; the dev values are in the `.env.example` files. For
production, see the EU data settings in [docs/voice-loop.md](docs/voice-loop.md#keeping-data-in-the-eu).
Never commit a `.env` file.

### Tests and offline self-play (no Docker, no keys)

```bash
cd services/session && pip install -e ".[dev]" && pytest -q
cd agent && pip install -e ".[dev]" && pytest -q
cd agent && python -m nego_agent.selfplay --runs 200 --llm leaky --counterpart prober
```

CI runs both test suites on every pull request.

## Status

- [x] Repo layout, session API, data schema, participant page
- [x] Exports in the Study 1 layout (turns, words, conversations), checked with nego-transcribe's step 6
- [x] Voice loop: LiveKit worker, track recording to EU storage, call logs ([docs/voice-loop.md](docs/voice-loop.md))
- [x] Zero-shot price agent: price policy, extractor, leak guard, offline self-play
- [ ] Wire the price agent into the voice worker (the worker still uses the plain prompt) and post the outcome
- [ ] First real conversation with Deepgram and OpenAI keys; price agent run against a real LLM
- [ ] Word timings in the turn data; the real study case to replace the placeholder
- [ ] Design pool, load test (50 sessions), EU deployment, pilot

See [CONTRIBUTING.md](CONTRIBUTING.md) for how we work together in this repo.

## License

[MIT](LICENSE)
