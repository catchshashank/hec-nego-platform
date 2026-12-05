"""Rule-based reading of prices out of a transcribed turn.

Thin wrapper over extractor.py, which does the parsing (digits, "230k", "one twenty",
"a hundred and twenty", "two thirty") and also converts amounts to case units and tells
prices apart from other numbers. The guard uses extractor.py directly. This module keeps
the simple raw-amount API and is the baseline for the 100 hand-labelled utterances test.
"""

from .extractor import extract_offer, parse_mentions


def extract_prices(text: str) -> list[float]:
    """All amounts mentioned in a turn, in order, in raw currency ("230k" -> 230000)."""
    return [m.value for m in parse_mentions(text, unit_scale=1.0)]


def last_offer(text: str) -> float | None:
    prices = extract_prices(text)
    return prices[-1] if prices else None


__all__ = ["extract_prices", "last_offer", "extract_offer", "parse_mentions"]
