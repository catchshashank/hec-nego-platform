"""Negotiation case definition and private-value draws.

A case holds the public facts both sides see, and for each role the range
from which that role's private value (reservation price) is drawn. The
bargaining zone is therefore randomised per session: it exists when the
buyer's value is above the seller's value, and its width varies.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

ROLES = ("buyer", "seller")


def other_role(role: str) -> str:
    if role not in ROLES:
        raise ValueError(f"unknown role {role!r}")
    return "seller" if role == "buyer" else "buyer"


@dataclass(frozen=True)
class RoleSpec:
    value_range: tuple[float, float]
    brief: str


@dataclass(frozen=True)
class Case:
    case_id: str
    title: str
    description: str
    unit_label: str  # how prices are spoken, e.g. "thousand euros"
    unit_scale: float  # raw currency per case unit, e.g. 1000
    price_band: tuple[float, float]  # plausible prices, in case units
    roles: dict[str, RoleSpec]
    case_numbers: tuple[float, ...] = field(default_factory=tuple)

    @classmethod
    def from_dict(cls, d: dict) -> "Case":
        roles = {
            r: RoleSpec(value_range=tuple(spec["value_range"]), brief=spec["brief"])
            for r, spec in d["roles"].items()
        }
        return cls(
            case_id=d["case_id"],
            title=d["title"],
            description=d["description"],
            unit_label=d.get("unit_label", ""),
            unit_scale=float(d.get("unit_scale", 1)),
            price_band=tuple(d["price_band"]),
            roles=roles,
            case_numbers=tuple(d.get("case_numbers", ())),
        )

    def format_price(self, price: float) -> str:
        p = int(price) if float(price).is_integer() else round(price, 1)
        return f"{p} {self.unit_label}".strip()


def load_case(path: str | Path | None = None) -> Case:
    """Load a case JSON file. With no path, load the bundled placeholder case."""
    if path is None:
        text = (
            resources.files("nego_agent")
            .joinpath("cases/b2b_supply_contract.json")
            .read_text(encoding="utf-8")
        )
    else:
        text = Path(path).read_text(encoding="utf-8")
    return Case.from_dict(json.loads(text))


def draw_private_value(case: Case, role: str, rng: random.Random) -> int:
    """Draw a role's private value uniformly (whole units) from its range."""
    lo, hi = case.roles[role].value_range
    return rng.randint(int(lo), int(hi))
