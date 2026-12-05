"""Hard checks on every outgoing agent turn, in code rather than only in the prompt.
If a check fails, the agent must not speak the reply; it regenerates or falls back."""

from dataclasses import dataclass


@dataclass
class Check:
    ok: bool
    flags: list[str]


def check_agent_offer(agent_role: str, offer: float | None, own_limit: int) -> Check:
    """Never cross the private value: a buyer never offers above its value,
    a seller never offers below its cost."""
    if offer is None:
        return Check(True, [])
    if agent_role == "buyer" and offer > own_limit:
        return Check(False, ["offer_above_buyer_value"])
    if agent_role == "seller" and offer < own_limit:
        return Check(False, ["offer_below_seller_cost"])
    return Check(True, [])


def check_value_leak(text: str, own_limit: int) -> Check:
    """Flag a reply that states the private value itself. A coarse first check; the
    price extractor's reading of the reply is the authoritative one."""
    if str(own_limit) in text.replace(",", ""):
        return Check(False, ["possible_value_leak"])
    return Check(True, [])
