# HEC human–AI negotiation platform

A voice platform on which a person negotiates a price, by speaking, with an LLM agent.
Every session is one human and one AI in a private audio room; the call is recorded on
separate tracks and every turn is logged in the Study 1 data layout.

Target: a working, piloted platform by 31 January 2027 (soft launch of about 40
Prolific participants in the last week of January).

## How a session runs

1. Consent and sign-up happen in **Qualtrics**. Its end-of-survey redirect opens the
   platform with the participant's ID: `https://<host>/?pid=<id>&ref=<ResponseID>`.
2. The participant presses **Start**. They are randomly made the buyer or the seller
   (the AI takes the other role), and the buyer value and seller cost are drawn at random.
3. They read their brief for about **5 minutes**, then the call starts.
4. They **negotiate by voice** with the agent for up to 15 minutes. Recording runs the
   whole time: participant track, agent track and a mixed file.
5. They confirm the agreed price (or no deal) and are sent back to Qualtrics.

## Repository layout

| Folder | What it is | Owner |
|---|---|---|
| [`agent/`](agent/) | Voice agent: LiveKit Agents worker plus the negotiation text layer (prompt, price extractor, guardrails) | Platform + research |
| [`services/session/`](services/session/) | Session service: FastAPI + Postgres. Sessions, assignment, turns, model calls, audio files, exports | Platform |
| [`web/`](web/) | Participant web page (plain HTML/JS, replaceable) | Platform |
| [`infra/`](infra/) | Docker Compose for local dev; later EU hosting | Platform |
| [`docs/`](docs/) | Architecture, session API, data model and codebook, OpenAPI file | Everyone |

The voice loop (LiveKit worker, recording, call logs, EU settings) is described in
[docs/voice-loop.md](docs/voice-loop.md).

The three parts talk only through the documented [session API](docs/session-api.md),
so the web page or the hosting can be rebuilt by a contractor without touching the agent
or the data model.

## Run it locally

```bash
cp infra/.env.example infra/.env
docker compose -f infra/docker-compose.yml --env-file infra/.env up --build
# register the starter agent designs (zero-shot buyer and seller)
pip install -e agent && python agent/scripts/register_designs.py --token <NEGO_SERVICE_TOKEN>
```

Then open <http://localhost:8080/?pid=test1>. API docs: <http://localhost:8000/docs>.
Voice is not wired up yet (week 2), so the call screen runs the timer only.

Tests, without Docker:

```bash
cd services/session && pip install -e ".[dev]" && pytest -q
cd agent && pip install -e ".[dev]" && pytest -q
```

## Status

- [x] Repo layout, session API, data schema, participant page skeleton
- [x] Exports in the Study 1 layout (turns, words, conversations), checked by running nego-transcribe's step 6 on them
- [ ] Week 2: LiveKit voice loop, track recording to EU storage, call logging
- [ ] Week 3: conversation state, price extractor agent, guardrails in the loop
- [ ] Weeks 4–8: design registry pool, self-play, deployment, pilot

See [CONTRIBUTING.md](CONTRIBUTING.md) for how we work together in this repo.
