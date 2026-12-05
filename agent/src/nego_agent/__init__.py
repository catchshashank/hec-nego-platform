"""Negotiation agent. The text layer (prompt, price policy, price extraction,
guardrails) lives here and does not depend on the voice framework, so it can be tested
offline and in self-play."""

from .agent import AgentDesign, AgentTurn, NegotiationAgent
from .case import Case, draw_private_value, load_case
from .extractor import extract_offer, parse_mentions
from .guard import GuardContext, check_outgoing
from .policy import Action, Decision, PolicyParams, PricePolicy

__all__ = [
    "Action", "AgentDesign", "AgentTurn", "Case", "Decision", "GuardContext",
    "NegotiationAgent", "PolicyParams", "PricePolicy", "check_outgoing",
    "draw_private_value", "extract_offer", "load_case", "parse_mentions",
]
