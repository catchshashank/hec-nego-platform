"""Rule-based fallback for reading a price out of a transcribed turn.

The main extractor is a separate LLM call (as in the A2A setup); this parser is the cheap,
deterministic cross-check and the baseline for the 100 hand-labelled utterances test.
Handles "120", "$120", "120k", "one twenty", "a hundred and twenty", "two thirty".
"""

import re

_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
         "eighty": 80, "ninety": 90}
_NUMBER_WORDS = set(_UNITS) | set(_TENS) | {"hundred", "thousand", "and", "a"}

_DIGITS = re.compile(r"\$?\s*(\d+(?:[.,]\d+)?)\s*(k|thousand)?\b", re.I)


def _two_digit(words: list[str]) -> int | None:
    if not words:
        return None
    if len(words) == 1:
        return _UNITS.get(words[0], _TENS.get(words[0]))
    if len(words) == 2 and words[0] in _TENS and words[1] in _UNITS:
        return _TENS[words[0]] + _UNITS[words[1]]
    return None


def _words_to_number(words: list[str]) -> int | None:
    words = [w for w in words if w != "and"]
    if not words:
        return None
    if words[0] == "a":
        words = ["one", *words[1:]]
    if "hundred" in words:
        i = words.index("hundred")
        head, tail = _two_digit(words[:i]), words[i + 1:]
        if head is None:
            return None
        rest = _two_digit(tail) if tail else 0
        return None if rest is None else head * 100 + rest
    # "one twenty" / "two thirty": hundreds digit followed by a two-digit number
    if len(words) >= 2 and words[0] in _UNITS and 1 <= _UNITS[words[0]] <= 9:
        rest = _two_digit(words[1:])
        if rest is not None and rest >= 10:
            return _UNITS[words[0]] * 100 + rest
    return _two_digit(words)


def extract_prices(text: str) -> list[float]:
    """All prices mentioned in a turn, in order."""
    found: list[tuple[int, float]] = []
    for m in _DIGITS.finditer(text):
        value = float(m.group(1).replace(",", ""))
        if m.group(2):
            value *= 1000
        found.append((m.start(), value))

    tokens = [(t.group(0).lower(), t.start()) for t in re.finditer(r"[A-Za-z]+", text)]
    i = 0
    while i < len(tokens):
        if tokens[i][0] in _NUMBER_WORDS and tokens[i][0] not in ("and", "a"):
            j = i
            while j < len(tokens) and tokens[j][0] in _NUMBER_WORDS:
                j += 1
            start = i - 1 if i > 0 and tokens[i - 1][0] == "a" and tokens[i][0] == "hundred" else i
            n = _words_to_number([w for w, _ in tokens[start:j]])
            if n is not None:
                found.append((tokens[start][1], float(n)))
            i = j
        else:
            i += 1
    return [v for _, v in sorted(found)]


def last_offer(text: str) -> float | None:
    prices = extract_prices(text)
    return prices[-1] if prices else None
