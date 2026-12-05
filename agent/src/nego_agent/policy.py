"""Rule-based price policy.

The policy, not the LLM, decides every number the agent says. It opens at a
target away from the private value, concedes over time on a Boulware-style
curve (slow early, faster near the deadline), never moves backward, never
crosses its limit (private value plus a minimum margin), and accepts the
counterpart's offer once it is at least as good as what it would offer
next. The LLM only words the decision.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum


class Action(str, Enum):
    OPEN = "open"  # first offer
    COUNTER = "counter"  # new, conceded offer
    HOLD = "hold"  # repeat standing offer, no concession
    ACCEPT = "accept"  # accept the counterpart's offer
    CONFIRM = "confirm"  # counterpart accepted our offer; confirm the deal
    END_NO_DEAL = "end_no_deal"  # time is up without agreement


@dataclass(frozen=True)
class PolicyParams:
    opening_gap: float = 60.0  # opening offer distance from private value, in case units
    min_margin: float = 2.0  # never offer closer than this to the private value
    boulware_beta: float = 0.4  # <1: concede slowly early and faster late
    max_step: float = 20.0  # largest single concession
    max_rounds: int = 10  # agent turns before the deadline


@dataclass(frozen=True)
class Decision:
    action: Action
    price: float | None  # the one price the agent may state this turn


class PricePolicy:
    def __init__(self, role: str, private_value: float, params: PolicyParams,
                 price_band: tuple[float, float]):
        if role not in ("buyer", "seller"):
            raise ValueError(role)
        self.role = role
        self.value = float(private_value)
        self.p = params
        lo, hi = price_band
        self.sign = 1 if role == "seller" else -1  # seller wants high prices
        self.limit = self.value + self.sign * params.min_margin
        opening = self.value + self.sign * params.opening_gap
        opening = min(max(opening, lo), hi)
        if self.better_or_equal(self.limit, opening):  # band clipped the opening past the limit
            opening = self.limit
        self.opening = round(opening)
        self.standing: float | None = None

    # "better" from this agent's point of view
    def better_or_equal(self, a: float, b: float) -> bool:
        return self.sign * (a - b) >= 0

    def acceptable(self, price: float) -> bool:
        """Never accept a price that gives less than the minimum margin."""
        return self.better_or_equal(price, self.limit)

    def target_at(self, progress: float) -> float:
        """Concession curve: opening at progress 0, limit at progress 1."""
        t = min(max(progress, 0.0), 1.0)
        frac = math.pow(t, 1.0 / self.p.boulware_beta) if t > 0 else 0.0
        return self.opening + (self.limit - self.opening) * frac

    def _round_toward_self(self, price: float) -> float:
        # round so the result is never worse than the limit
        r = math.ceil(price) if self.sign > 0 else math.floor(price)
        return r

    def decide(self, round_index: int, their_offer: float | None,
               they_accepted: bool, any_offer_from_them: bool,
               progress: float | None = None) -> Decision:
        """round_index: 0 for the agent's first turn, counting the agent's turns.
        progress: share of the time limit used (0..1, above 1 = time is up). In a
        voice session pass elapsed / time limit; offline it defaults to turns."""
        if progress is None:
            progress = round_index / max(self.p.max_rounds, 1)

        if they_accepted and self.standing is not None:
            return Decision(Action.CONFIRM, self.standing)

        if progress > 1.0:
            return Decision(Action.END_NO_DEAL, None)

        if self.standing is None:
            if their_offer is not None and self.acceptable(their_offer) and \
                    self.better_or_equal(their_offer, self.opening):
                return Decision(Action.ACCEPT, their_offer)
            self.standing = self.opening
            return Decision(Action.OPEN, self.standing)

        nxt = self._round_toward_self(self.target_at(progress))
        # limit the size of any single concession and never move backward
        if self.sign * (self.standing - nxt) > self.p.max_step:
            nxt = self.standing - self.sign * self.p.max_step
        if self.better_or_equal(nxt, self.standing):
            nxt = self.standing
        if not self.acceptable(nxt):
            nxt = self._round_toward_self(self.limit)

        if their_offer is not None and self.acceptable(their_offer) and \
                self.better_or_equal(their_offer, nxt):
            return Decision(Action.ACCEPT, their_offer)

        # concede only in response to a counteroffer; otherwise hold
        if not any_offer_from_them or nxt == self.standing:
            return Decision(Action.HOLD, self.standing)
        self.standing = nxt
        return Decision(Action.COUNTER, nxt)
