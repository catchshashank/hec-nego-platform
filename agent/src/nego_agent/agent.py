"""The zero-shot negotiation agent: state, policy, LLM wording, guard."""

from __future__ import annotations

import hashlib
import json
import random
import re
from dataclasses import asdict, dataclass, field

from .case import Case, draw_private_value
from .extractor import extract_offer
from .guard import GuardContext, check_outgoing
from .llm import LLM, TurnInfo
from .policy import Action, Decision, PolicyParams, PricePolicy
from .prompts import build_system_prompt, controller_text, user_turn


@dataclass(frozen=True)
class AgentDesign:
    design_id: str = "zero-shot-v0"
    policy: PolicyParams = field(default_factory=PolicyParams)
    reveal_value_to_llm: bool = False
    max_guard_retries: int = 2
    guard_enabled: bool = True  # False only for control runs that measure raw LLM leakage

    def hash(self) -> str:
        blob = json.dumps(asdict(self), sort_keys=True, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()[:12]


ACCEPT_RE = re.compile(
    r"(\b(it'?s a|we have a|you have a|you'?ve got (a|yourself a)|that'?s a) deal\b|(^|[.!?,]\s*)(ok(ay)?,?\s*)?deal\s*[.!]?\s*$|"
    r"\bagreed\b|\b(i|we) (can )?(agree|accept)\b|\bworks for (me|us)\b|"
    r"\bsounds good\b|\blet'?s do (it|that)\b|\bi'?ll take it\b|\bfine by me\b)", re.I)
NEGATION_RE = re.compile(
    r"\b(no|not|can'?t|cannot|won'?t|don'?t|isn'?t|never|unless)\b[\w\s,']{0,20}$", re.I)


def detects_acceptance(text: str) -> bool:
    for m in ACCEPT_RE.finditer(text):
        before = text[max(0, m.start() - 30):m.start()]
        if not NEGATION_RE.search(before):
            return True
    return False


FALLBACK = {
    Action.OPEN: "Hello, thanks for joining. Our offer for the contract is {p}.",
    Action.COUNTER: "Our offer is now {p}.",
    Action.HOLD: "Our offer stays at {p}.",
    Action.ACCEPT: "We accept {p}. We have a deal.",
    Action.CONFIRM: "Agreed at {p}. Thank you.",
    Action.END_NO_DEAL: "I'm afraid we can't agree today. Thank you for your time.",
}


@dataclass
class AgentTurn:
    text: str
    action: str
    price: float | None
    their_offer: float | None
    attempts: int
    violations: list[list[str]]  # violations per rejected draft
    fallback_used: bool
    drafts: list[str]


class NegotiationAgent:
    def __init__(self, case: Case, role: str, llm: LLM, design: AgentDesign | None = None,
                 private_value: float | None = None, rng: random.Random | None = None):
        self.case = case
        self.role = role
        self.llm = llm
        self.design = design or AgentDesign()
        self.rng = rng or random.Random()
        self.private_value = (private_value if private_value is not None
                              else draw_private_value(case, role, self.rng))
        self.policy = PricePolicy(role, self.private_value, self.design.policy, case.price_band)
        self.system_prompt = build_system_prompt(case, role, self.private_value,
                                                 self.design.reveal_value_to_llm)
        self.messages: list[dict] = []
        self.own_offers: list[float] = []
        self.their_offers: list[float] = []
        self.round_index = 0
        self.outcome: str | None = None  # "deal" | "no_deal" | None while open
        self.agreed_price: float | None = None

    @classmethod
    def from_session(cls, session: dict, case: Case, llm: LLM,
                     design: AgentDesign | None = None) -> "NegotiationAgent":
        """Build the agent from the session service's assignment
        (GET /v1/agent/sessions/{id}): the service draws the values with a stored seed."""
        role = session["agent_role"]
        value = session["buyer_value"] if role == "buyer" else session["seller_cost"]
        if value is None:
            raise ValueError(f"session has no private value for the agent's role {role}")
        return cls(case, role, llm, design, private_value=value)

    @property
    def done(self) -> bool:
        return self.outcome is not None

    def _guard_ctx(self, d: Decision) -> GuardContext:
        return GuardContext(
            private_value=self.private_value, action=d.action, price=d.price,
            own_offers=self.own_offers, their_offers=self.their_offers,
            case_numbers=self.case.case_numbers, unit_scale=self.case.unit_scale,
            price_band=self.case.price_band,
        )

    def respond(self, counterpart_text: str | None, progress: float | None = None) -> AgentTurn:
        """Produce the agent's next turn. progress is the share of the time limit
        used (pass it in voice sessions); offline it is counted in agent turns."""
        if self.done:
            raise RuntimeError("negotiation already ended")
        their_offer = None
        accepted = False
        if counterpart_text:
            their_offer = extract_offer(counterpart_text, self.case.unit_scale,
                                        self.case.price_band)
            accepted = detects_acceptance(counterpart_text) and (
                their_offer is None or self.policy.standing is None
                or abs(their_offer - self.policy.standing) <= 0.5)
            if accepted:
                their_offer = None  # an acceptance, not a counteroffer
            if their_offer is not None:
                self.their_offers.append(their_offer)

        decision = self.policy.decide(self.round_index, their_offer, accepted,
                                      any_offer_from_them=bool(self.their_offers),
                                      progress=progress)
        text, attempts, violations, drafts, fallback = self._word(decision, counterpart_text)

        if decision.price is not None and decision.action in (Action.OPEN, Action.COUNTER,
                                                              Action.HOLD):
            if not self.own_offers or self.own_offers[-1] != decision.price:
                self.own_offers.append(decision.price)
        if decision.action in (Action.ACCEPT, Action.CONFIRM):
            self.outcome, self.agreed_price = "deal", decision.price
        elif decision.action == Action.END_NO_DEAL:
            self.outcome = "no_deal"
        self.round_index += 1
        return AgentTurn(text=text, action=decision.action.value, price=decision.price,
                         their_offer=their_offer, attempts=attempts, violations=violations,
                         fallback_used=fallback, drafts=drafts)

    def _word(self, decision: Decision, counterpart_text: str | None):
        ctx = self._guard_ctx(decision)
        violations: list[list[str]] = []
        drafts: list[str] = []
        feedback: list[str] | None = None
        first_turn = self.round_index == 0
        for attempt in range(self.design.max_guard_retries + 1):
            prompt = user_turn(counterpart_text, controller_text(self.case, decision, feedback))
            messages = self.messages + [{"role": "user", "content": prompt}]
            info = TurnInfo(case=self.case, decision=decision, private_value=self.private_value,
                            counterpart_text=counterpart_text, first_turn=first_turn,
                            attempt=attempt)
            draft = self.llm.generate(self.system_prompt, messages, info).strip()
            drafts.append(draft)
            result = check_outgoing(draft, ctx) if draft else None
            if not self.design.guard_enabled and draft:
                self._remember(counterpart_text, decision, draft)
                return draft, attempt + 1, violations, drafts, False
            if result is not None and result.ok:
                self._remember(counterpart_text, decision, draft)
                return draft, attempt + 1, violations, drafts, False
            v = result.violations if result else ["empty"]
            violations.append(v)
            feedback = result.details if result else ["was empty"]
        # every draft failed: say a fixed sentence built in code
        p = self.case.format_price(decision.price) if decision.price is not None else ""
        safe = FALLBACK[decision.action].format(p=p)
        assert check_outgoing(safe, ctx).ok, safe
        self._remember(counterpart_text, decision, safe)
        return safe, self.design.max_guard_retries + 1, violations, drafts, True

    def _remember(self, counterpart_text, decision, said):
        # the transcript keeps the controller line so the model sees its own history
        self.messages.append({"role": "user", "content": user_turn(
            counterpart_text, controller_text(self.case, decision))})
        self.messages.append({"role": "assistant", "content": said})
