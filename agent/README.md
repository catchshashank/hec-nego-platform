# Voice agent

The LiveKit Agents worker and the negotiation text layer.

- `src/nego_agent/prompts.py`: zero-shot system prompt, following the A2A setup
  (role, product info, budget, guidelines, constraints). Replace with the exact
  replicated prompt before the pilot.
- `src/nego_agent/price_extractor.py`: rule-based reading of spoken prices ("one twenty",
  "230k"). A cross-check for the LLM price-extractor agent.
- `src/nego_agent/guardrails.py`: hard checks on every outgoing offer (never cross the
  private value, no value leak).
- `src/nego_agent/session_client.py`: client for the session service's agent endpoints.
- `src/nego_agent/worker.py`: LiveKit entrypoint (`python -m nego_agent dev`); see [docs/voice-loop.md](../docs/voice-loop.md) for the voice loop, recording and call log.
- `designs/`: agent designs registered with `scripts/register_designs.py`.

The bargaining zone is drawn by the session service and handed to the agent, so the
draw is stored with its seed.
