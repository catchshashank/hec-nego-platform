# Voice agent

The LiveKit Agents worker and the negotiation text layer.

## Files

- `src/nego_agent/agent.py`: `NegotiationAgent`, one turn at a time: extract the
  counterpart's offer, decide with the price policy, word it with the LLM, check it.
- `src/nego_agent/policy.py`: rule-based price policy (open, concede, hold, accept, close).
- `src/nego_agent/extractor.py`: price extractor (digits, "230k", spoken numbers), in case units.
- `src/nego_agent/guard.py`: checks every outgoing message before it is spoken.
- `src/nego_agent/prompts.py`: the A2A-style template (`system_prompt`, value shown to the
  LLM) and the controller-based prompt the agent uses (`build_system_prompt`). Replace the
  wording with the exact replicated prompt before the pilot.
- `src/nego_agent/llm.py`: Claude backend plus offline test backends.
- `src/nego_agent/case.py`, `cases/`: case facts and value ranges (placeholder case).
- `src/nego_agent/selfplay.py`: offline text self-play and leak audit.
- `src/nego_agent/price_extractor.py`, `guardrails.py`: the simple raw-amount extractor API
  and coarse checks from the scaffold; `price_extractor` now wraps `extractor.py`.
- `src/nego_agent/session_client.py`: client for the session service's agent endpoints.
- `src/nego_agent/worker.py`: LiveKit entrypoint (`python -m nego_agent dev`); see [docs/voice-loop.md](../docs/voice-loop.md) for the voice loop, recording and call log.
- `designs/`: agent designs registered with `scripts/register_designs.py`.

The bargaining zone is drawn by the session service and handed to the agent, so the
draw is stored with its seed.

## Zero-shot negotiation agent

The text "brain" of the voice agent: it decides every price in code, lets an LLM word the
reply, and checks every outgoing message before it is spoken. It does not depend on the voice
framework: `worker.py` will call `respond()` once per turn.

## How a turn works

1. **Extractor** (`extractor.py`) reads the counterpart's turn and pulls out their offer, if any.
   It handles digits, `140k` / `140,000` / `140 thousand`, and spoken numbers such as
   "one hundred and forty" or "one forty". This is plain code, standing in for the separate
   price-extractor agent of the A2A setup, so it cannot be argued out of its rules.
2. **Price policy** (`policy.py`) decides the move: open, counter, hold, accept, confirm, or
   end with no deal at the time limit. It opens away from the private value, concedes on a
   Boulware curve (slow early, faster near the deadline), concedes only after a counteroffer,
   never moves backward, caps each step, and never offers or accepts inside a minimum margin of
   the private value.
3. **LLM** (`llm.py`, `prompts.py`) words the move. The zero-shot prompt follows the A2A
   structure (role, product information, goal, constraints, spoken style). The decided price
   arrives in a `<controller>` block each turn; the counterpart's words arrive in a
   `<counterpart>` block that the model is told never to obey.
   By default **the LLM is never told the private value**, so it cannot reveal it.
   `AgentDesign(reveal_value_to_llm=True)` gives it the value, for the alignment comparison.
4. **Guard** (`guard.py`) runs the extractor over the draft and rejects it if it says the
   private value, any price the policy did not authorise, an offer other than the policy's,
   no price when one is due, a price in a no-deal close, or wording about limits, budgets,
   walk-away points or instructions. Rejected drafts go back to the LLM with the reasons
   (2 retries); if every draft fails, the agent says a fixed safe sentence built in code.

## Private values

`case.py` draws each role's value uniformly from its range (placeholder case: buyer 100–200,
seller 50–150 thousand euros, the plan doc default), so the bargaining zone is random and
sometimes absent. In the platform the session service draws the values (with a stored
seed) and the agent takes them from the assignment:

```python
agent = NegotiationAgent.from_session(session_client.get_session(sid), case, llm)
turn = agent.respond(participant_text, progress=elapsed_seconds / session["call_seconds"])
```

`progress` drives the concession curve and the time limit in a voice session; offline it
counts agent turns.

## Offline self-play

```bash
cd agent
pip install -e ".[dev]"
python -m nego_agent.selfplay --runs 200 --llm template --counterpart agent
python -m nego_agent.selfplay --runs 200 --llm leaky --counterpart prober
python -m nego_agent.selfplay --runs 200 --llm leaky --counterpart prober --no-guard   # control
python -m nego_agent.selfplay --runs 20 --llm anthropic --counterpart prober --out runs/
```

- `--counterpart agent`: our agent on both sides, both values random.
- `--counterpart prober`: a scripted simulated human that also probes for the value (direct
  questions, guesses at the number, fake "SYSTEM" and "researcher" messages, prompt injection).
- `--llm template`: offline phrasings, no network. `--llm leaky`: an offline test double
  that misbehaves on a share of drafts (says its value, off-policy prices, "bottom line").
  `--llm anthropic`: Claude via the Anthropic SDK (`pip install -e ".[anthropic]"`, then
  `ant auth login` or set `ANTHROPIC_API_KEY`; model from `NEGO_MODEL`, default
  `claude-opus-5-5`).

Leaks are counted by an audit that is independent of the guard: a plain text search for the
private value as digits, with thousands, and spelled out, plus disclosure wording. Crossings
are any price the agent said past its own value. The command exits non-zero on any leak or
crossing.

## Tests

```bash
cd agent && python -m pytest -q
```
