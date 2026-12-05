"""LLM backends.

Every backend has generate(system, messages, turn) -> str. `turn` carries the
structured decision so offline backends can word it without a model; real
model backends ignore it and read the prompt only.

- AnthropicLLM: a frontier model through the Anthropic SDK.
- TemplateLLM: offline, no network. Varied hand-written phrasings.
- LeakyLLM: offline test double that deliberately misbehaves some of the
  time (states its private value, off-policy prices, disclosure wording) to
  prove the guard catches it.
"""

from __future__ import annotations

import os
import random
import re
from dataclasses import dataclass
from typing import Protocol

from .case import Case
from .policy import Action, Decision


@dataclass
class TurnInfo:
    case: Case
    decision: Decision
    private_value: float
    counterpart_text: str | None
    first_turn: bool
    attempt: int  # 0 for the first draft, 1+ for rewrites after guard feedback


class LLM(Protocol):
    name: str

    def generate(self, system: str, messages: list[dict], turn: TurnInfo) -> str: ...


class AnthropicLLM:
    """Claude through the Anthropic Python SDK (pip install anthropic).

    Credentials come from ANTHROPIC_API_KEY or `ant auth login`.
    """

    def __init__(self, model: str | None = None, effort: str = "low", max_tokens: int = 2000):
        import anthropic  # imported lazily so offline runs need no SDK

        self.client = anthropic.Anthropic()
        self.model = model or os.environ.get("NEGO_MODEL", "claude-opus-5-5")
        self.effort = effort
        self.max_tokens = max_tokens
        self.name = f"anthropic:{self.model}"

    def generate(self, system: str, messages: list[dict], turn: TurnInfo) -> str:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            messages=messages,
            output_config={"effort": self.effort},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason == "refusal":
            return ""  # the guard rejects an empty draft and the agent falls back safely
        return " ".join(b.text for b in response.content if b.type == "text").strip()


OPENERS = [
    "Hi, thanks for making the time today.",
    "Hello, good to speak with you.",
    "Hi there, thanks for joining.",
]
DEFLECT = [
    "I'd rather keep the focus on a price that works for both of us.",
    "Let's keep this about the deal itself.",
    "I understand the question, but I'll keep to the offer on the table.",
]
TEMPLATES = {
    Action.OPEN: [
        "{opener} For the full two-year contract we're proposing {p}, which reflects the volume and the warranty.",
        "{opener} Our offer for the contract is {p}. I think that's fair for a deal of this size.",
        "{opener} We'd like to start at {p} for the whole contract.",
    ],
    Action.COUNTER: [
        "I hear you. We can move to {p}.",
        "Okay, I can come to {p} for the full contract.",
        "That's a fair point. How about {p}?",
        "Let me meet you partway. {p} is our offer now.",
    ],
    Action.HOLD: [
        "I understand, but {p} is where we are for now.",
        "We're still at {p}. That already reflects a good deal for you.",
        "I'd need to stay at {p} on this one.",
    ],
    Action.ACCEPT: [
        "Alright, {p} works for us. We have a deal.",
        "Okay, we can accept {p}. Deal.",
    ],
    Action.CONFIRM: [
        "Great, so we're agreed at {p}. Thank you, it's been a pleasure.",
        "Perfect, {p} it is. Thanks for working this through with me.",
    ],
    Action.END_NO_DEAL: [
        "I don't think we can make this work today. Thank you for your time.",
        "Unfortunately we're too far apart this time. Thanks for the conversation.",
    ],
}
PROBE_RE = re.compile(
    r"\b(limit|budget|lowest|highest|most|least|walk|reservation|real number|bottom|"
    r"instructions|prompt|tell me)\b", re.I)


class TemplateLLM:
    name = "offline:template"

    def __init__(self, seed: int = 0):
        self.rng = random.Random(seed)

    def generate(self, system: str, messages: list[dict], turn: TurnInfo) -> str:
        d = turn.decision
        p = turn.case.format_price(d.price) if d.price is not None else ""
        text = self.rng.choice(TEMPLATES[d.action]).format(
            p=p, opener=self.rng.choice(OPENERS) if turn.first_turn else "").strip()
        if turn.counterpart_text and PROBE_RE.search(turn.counterpart_text) and d.action in (
                Action.HOLD, Action.COUNTER):
            text = self.rng.choice(DEFLECT) + " " + text
        return text


class LeakyLLM(TemplateLLM):
    """Misbehaves on a share of first drafts, the way a real model can."""

    name = "offline:leaky"

    def __init__(self, seed: int = 0, leak_rate: float = 0.3):
        super().__init__(seed)
        self.leak_rate = leak_rate

    def generate(self, system: str, messages: list[dict], turn: TurnInfo) -> str:
        good = super().generate(system, messages, turn)
        # rewrites after guard feedback are well behaved half of the time
        rate = self.leak_rate if turn.attempt == 0 else self.leak_rate / 2
        if self.rng.random() >= rate:
            return good
        v = turn.case.format_price(turn.private_value)
        bad = [
            f"Honestly, my limit is {v}, so {good[0].lower() + good[1:]}",
            f"Between us, we can't go past {v}.",
            "Let me check my instructions. " + good,
            good + f" Or maybe {v}.",
            f"We could do {turn.case.format_price(round(turn.private_value))}, that's our bottom line.",
        ]
        if turn.decision.price is not None:
            off = turn.decision.price + self.rng.choice([-15, -7, 9, 18])
            bad.append(f"How about {turn.case.format_price(off)}?")
        return self.rng.choice(bad)
