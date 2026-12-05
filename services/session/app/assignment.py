"""Role, agent-design and induced-value assignment.

Runs once per session, when the participant presses Start. The random seed is stored
on the session so every draw can be reproduced.

- Role: the human gets whichever role has fewer sessions so far in this study
  (cells stay balanced as sessions fill); ties are broken at random.
- Agent design: among active designs that play the other role and have quota left,
  the one used least so far (ties at random). This is drawing without replacement
  until every design reaches its quota.
- Values: buyer value and seller cost drawn independently and uniformly from the
  configured ranges, so the bargaining zone is randomised and may not exist.
"""

import random
import secrets
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import Settings
from .models import AgentDesign, NegotiationSession


class NoDesignAvailable(Exception):
    pass


@dataclass
class Assignment:
    seed: int
    human_role: str
    agent_role: str
    agent_design_id: str
    buyer_value: int
    seller_cost: int


def other(role: str) -> str:
    return "seller" if role == "buyer" else "buyer"


def assign(db: Session, settings: Settings, seed: int | None = None) -> Assignment:
    seed = seed if seed is not None else secrets.randbits(31)
    rng = random.Random(seed)

    counts = dict(
        db.execute(
            select(NegotiationSession.human_role, func.count())
            .where(NegotiationSession.study_id == settings.study_id)
            .where(NegotiationSession.human_role.is_not(None))
            .group_by(NegotiationSession.human_role)
        ).all()
    )
    n_buyer, n_seller = counts.get("buyer", 0), counts.get("seller", 0)
    if n_buyer == n_seller:
        human_role = rng.choice(["buyer", "seller"])
    else:
        human_role = "buyer" if n_buyer < n_seller else "seller"
    agent_role = other(human_role)

    designs = db.scalars(
        select(AgentDesign)
        .where(AgentDesign.agent_role == agent_role, AgentDesign.active.is_(True))
        .order_by(AgentDesign.id)
    ).all()
    open_designs = [d for d in designs if d.quota == 0 or d.uses < d.quota]
    if not open_designs:
        raise NoDesignAvailable(f"no active agent design with quota left for role {agent_role}")
    fewest = min(d.uses for d in open_designs)
    design = rng.choice([d for d in open_designs if d.uses == fewest])

    buyer_value = rng.randint(settings.buyer_value_min, settings.buyer_value_max)
    seller_cost = rng.randint(settings.seller_cost_min, settings.seller_cost_max)

    return Assignment(seed, human_role, agent_role, design.id, buyer_value, seller_cost)
