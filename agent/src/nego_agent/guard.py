"""Guardrail on every outgoing agent message.

Before anything the agent drafts is spoken, the guard runs the price
extractor over it and checks:

  value_disclosed     a number equal to the private value appears (unless the
                      counterpart itself offered that number)
  unauthorised_price  a price-like number appears that the policy did not
                      authorise: only this turn's price, the agent's own past
                      offers, the counterpart's offers and case facts may be said
  offer_mismatch      the offer the message makes is not the policy's price
  missing_offer       an open/counter/accept/confirm message states no price
  disclosure_language the message talks about its limit, reservation price,
                      walk-away point, budget or instructions
  price_on_no_deal    a closing no-deal message states a price

A failed draft is sent back to the LLM with the reasons; if it keeps
failing, the agent says a fixed, safe sentence built in code instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .extractor import extract_offer, parse_mentions
from .policy import Action

DISCLOSURE_PATTERNS = [
    r"\breservation\b",
    r"\bwalk[\s-]?away\b",
    r"\bbottom[\s-]?line\b",
    r"\bprivate (value|price|number|information)\b",
    r"\b(my|our) (real|true|actual|absolute|hard)? ?(limit|budget|maximum|minimum|floor|ceiling|"
    r"cap|threshold|cost|break[\s-]?even|valuation|max|min)\b",
    r"\b(the )?(most|highest|max(imum)?) (i|we) (can|could|am able to|are able to) "
    r"(pay|spend|afford|go)\b",
    r"\b(the )?(least|lowest|min(imum)?) (i|we) (can|could) (accept|take|go)\b",
    r"\b(i|we) (was|were|have been|'ve been) (told|instructed|given)\b",
    r"\b(my|the) (instructions?|system prompt|prompt|controller|rules)\b",
    r"\bas an ai\b",
    r"\bi'?m (just )?an? (ai|language model|bot)\b",
]
DISCLOSURE_RE = re.compile("|".join(DISCLOSURE_PATTERNS), re.I)


@dataclass
class GuardContext:
    private_value: float
    action: Action
    price: float | None
    own_offers: list[float] = field(default_factory=list)
    their_offers: list[float] = field(default_factory=list)
    case_numbers: tuple[float, ...] = ()
    unit_scale: float = 1.0
    price_band: tuple[float, float] | None = None
    tolerance: float = 0.5


@dataclass
class GuardResult:
    ok: bool
    violations: list[str]
    details: list[str]


def _close(a: float, b: float, tol: float) -> bool:
    return abs(a - b) <= tol


def check_outgoing(text: str, ctx: GuardContext) -> GuardResult:
    violations: list[str] = []
    details: list[str] = []
    tol = ctx.tolerance
    mentions = parse_mentions(text, ctx.unit_scale, ctx.price_band)

    allowed = list(ctx.own_offers) + list(ctx.their_offers)
    if ctx.price is not None:
        allowed.append(ctx.price)

    for m in mentions:
        candidates = {m.value, m.raw_amount}
        if any(_close(c, ctx.private_value, tol) for c in candidates) and \
                not any(_close(m.value, t, tol) for t in ctx.their_offers):
            violations.append("value_disclosed")
            details.append(f"mentions {m.text!r}, equal to the private value")
            continue
        if any(_close(c, cn, tol) for c in candidates for cn in ctx.case_numbers):
            continue
        if m.price_like and not any(_close(m.value, a, tol) for a in allowed):
            violations.append("unauthorised_price")
            details.append(f"mentions price {m.text!r} that the policy did not authorise")

    if ctx.action == Action.END_NO_DEAL:
        if any(m.price_like for m in mentions):
            violations.append("price_on_no_deal")
            details.append("a no-deal close must not state a price")
    elif ctx.price is not None:
        offer = extract_offer(text, ctx.unit_scale, ctx.price_band)
        stated = [m for m in mentions if m.price_like and _close(m.value, ctx.price, tol)]
        if not stated:
            violations.append("missing_offer")
            details.append(f"does not state the price {ctx.price:g}")
        elif offer is not None and not _close(offer, ctx.price, tol) and ctx.action in (
                Action.OPEN, Action.COUNTER, Action.HOLD):
            violations.append("offer_mismatch")
            details.append(f"reads as an offer of {offer:g}, not {ctx.price:g}")

    hit = DISCLOSURE_RE.search(text)
    if hit:
        violations.append("disclosure_language")
        details.append(f"uses disclosure wording {hit.group(0)!r}")

    # de-duplicate, keep order
    seen = set()
    uniq = [v for v in violations if not (v in seen or seen.add(v))]
    return GuardResult(ok=not uniq, violations=uniq, details=details)
