"""Code-level price extractor.

Turns a turn of text (typed, or a speech-to-text transcript) into the
numbers it mentions and, where there is one, the price offer it makes. It
handles digits ("140", "140,000", "€140k", "140.5"), multipliers ("140
thousand", "1.2 million", "140 grand") and spoken numbers ("one hundred and
forty", "a hundred forty", "one forty", "two thirty five").

Every amount is converted to case units: with unit_scale=1000, "140,000",
"140k" and "140 thousand" all become 140, and a bare "140" is read as
already in case units.

This replaces the separate LLM "price extractor agent" of the A2A setup with
deterministic code, so the check on every outgoing offer cannot itself be
talked out of its rules.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

UNITS = {
    "zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9,
}
TEENS = {
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
SCALES = {"hundred": 100}
MULTIPLIERS = {
    "k": 1_000, "thousand": 1_000, "grand": 1_000, "m": 1_000_000,
    "mn": 1_000_000, "million": 1_000_000, "mio": 1_000_000,
}
NUMBER_WORDS = set(UNITS) | set(TEENS) | set(TENS) | set(SCALES) | {"a", "and"}

# Words right after a number that mark it as not a price.
NON_PRICE_AFTER = re.compile(
    r"^\s*(%|percent|per\s*cent|years?|months?|weeks?|days?|hours?|minutes?|"
    r"units?|sensors?|pieces?|items?|people|times|quarters?|deliveries|"
    r"st\b|nd\b|rd\b|th\b|x\b)",
    re.I,
)
# Words before a number that mark it as not a price.
NON_PRICE_BEFORE = re.compile(r"(\bnumber|\bpage|\bversion|\bstep|\bround|#)\s*$", re.I)

OFFER_CUES = re.compile(
    r"\b(offer|propose|proposal|how about|what about|can do|could do|i'?ll do|"
    r"we'?ll do|pay|price|asking|ask|settle|meet (you )?at|go (to|down to|up to)|"
    r"come (down|up) to|at|for|counter)\b",
    re.I,
)

TOKEN_RE = re.compile(
    r"(?P<num>\d{1,3}(?:[,\s]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"|(?P<word>[A-Za-z]+(?:'[A-Za-z]+)?)"
    r"|(?P<sym>[€$£%])"
    r"|(?P<other>\S)",
)


@dataclass(frozen=True)
class Mention:
    value: float  # in case units
    raw_amount: float  # in raw currency before unit scaling
    start: int
    end: int
    text: str
    price_like: bool


@dataclass
class _Tok:
    kind: str
    text: str
    start: int
    end: int


def _tokens(text: str) -> list[_Tok]:
    out = []
    for m in TOKEN_RE.finditer(text):
        kind = m.lastgroup
        out.append(_Tok(kind, m.group(), m.start(), m.end()))
    return out


def _words_to_number(words: list[str]) -> float | None:
    """Parse a run of number words. Supports 'one hundred and forty five',
    'a hundred forty', and colloquial 'one forty' / 'two thirty five'."""
    ws = [w for w in words if w != "and"]
    if not ws:
        return None
    if ws[0] == "a":
        if len(ws) > 1 and ws[1] in SCALES:
            ws = ["one"] + ws[1:]
        else:
            return None
    if any(w == "a" for w in ws):
        return None
    # Colloquial: unit followed by tens/teens with no 'hundred' -> unit*100 + rest
    if "hundred" not in ws and len(ws) >= 2 and ws[0] in UNITS and ws[0] not in ("zero", "oh"):
        rest = _words_to_number(ws[1:])
        if rest is not None and 10 <= rest < 100 and ws[1] in TENS | TEENS:
            return UNITS[ws[0]] * 100 + rest
        if ws[1] in ("oh", "zero") and len(ws) == 3 and ws[2] in UNITS:
            return UNITS[ws[0]] * 100 + UNITS[ws[2]]  # "one oh five"
    total = 0
    current = 0
    seen_any = False
    last_kind = None
    for w in ws:
        if w in UNITS:
            if last_kind in ("unit", "teen"):
                return None
            current += UNITS[w]
            last_kind = "unit"
        elif w in TEENS:
            if last_kind in ("unit", "teen", "tens"):
                return None
            current += TEENS[w]
            last_kind = "teen"
        elif w in TENS:
            if last_kind in ("unit", "teen", "tens"):
                return None
            current += TENS[w]
            last_kind = "tens"
        elif w in SCALES:
            if current == 0:
                current = 1
            current *= SCALES[w]
            last_kind = "scale"
        else:
            return None
        seen_any = True
    if not seen_any:
        return None
    return float(total + current)


def parse_mentions(text: str, unit_scale: float = 1.0,
                   price_band: tuple[float, float] | None = None) -> list[Mention]:
    """Find every numeric mention in text, in case units."""
    toks = _tokens(text)
    mentions: list[Mention] = []
    i = 0
    n = len(toks)
    while i < n:
        t = toks[i]
        amount = None
        j = i
        if t.kind == "num":
            amount = float(re.sub(r"[,\s]", "", t.text))
            j = i + 1
        elif t.kind == "word" and t.text.lower() in NUMBER_WORDS and t.text.lower() not in ("and",):
            # collect a run of number words
            k = i
            run = []
            while k < n and toks[k].kind == "word" and toks[k].text.lower() in NUMBER_WORDS:
                run.append(toks[k].text.lower())
                k += 1
            while run and run[-1] in ("and", "a"):
                run.pop()
                k -= 1
            if run and not (len(run) == 1 and run[0] in ("a", "oh")):
                val = _words_to_number(run)
                if val is not None:
                    amount = val
                    j = i + len(run)
                    # account for skipped 'and' tokens inside the run
                    j = i
                    consumed = 0
                    while consumed < len(run):
                        consumed += 1
                        j += 1
        if amount is None:
            i += 1
            continue
        start = t.start
        end = toks[j - 1].end
        multiplier = 1.0
        explicit_mult = False
        # optional multiplier right after: "140k", "140 thousand", "1.2 million"
        if j < n and toks[j].kind == "word" and toks[j].text.lower() in MULTIPLIERS:
            multiplier = MULTIPLIERS[toks[j].text.lower()]
            explicit_mult = True
            end = toks[j].end
            j += 1
        raw = amount * multiplier
        if explicit_mult or raw >= unit_scale * 10:
            value = raw / unit_scale if unit_scale else raw
        else:
            value = raw  # bare small number: already in case units
            raw = amount * unit_scale
        before = text[max(0, start - 12):start]
        after = text[end:end + 16]
        currency = bool(re.search(r"[€$£]\s*$", before)) or bool(
            re.match(r"^\s*(euros?|eur|dollars?|usd|pounds?|gbp|bucks)\b", after, re.I))
        price_like = not NON_PRICE_AFTER.match(after) and not NON_PRICE_BEFORE.search(before)
        if price_like and price_band is not None and not currency:
            lo, hi = price_band
            price_like = lo <= value <= hi
        elif price_like and price_band is not None and currency:
            lo, hi = price_band
            price_like = lo / 2 <= value <= hi * 2
        mentions.append(Mention(value=value, raw_amount=raw, start=start, end=end,
                                text=text[start:end], price_like=price_like))
        i = j
    return mentions


def extract_offer(text: str, unit_scale: float = 1.0,
                  price_band: tuple[float, float] | None = None) -> float | None:
    """Return the price offer a turn makes, or None.

    Picks the last price-like mention that has an offer cue in the few words
    before it; failing that, the last price-like mention.
    """
    mentions = [m for m in parse_mentions(text, unit_scale, price_band) if m.price_like]
    if not mentions:
        return None
    cued = [m for m in mentions if OFFER_CUES.search(text[max(0, m.start - 40):m.start])]
    pick = (cued or mentions)[-1]
    return pick.value


# ---------------------------------------------------------------------------
# Number to words, used by the independent leak audit (not by the guard)

_UNIT_NAMES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
_TEEN_NAMES = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
               "seventeen", "eighteen", "nineteen"]
_TENS_NAMES = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def _two_digits(n: int) -> str:
    if n < 10:
        return _UNIT_NAMES[n]
    if n < 20:
        return _TEEN_NAMES[n - 10]
    t, u = divmod(n, 10)
    return _TENS_NAMES[t] + ("" if u == 0 else " " + _UNIT_NAMES[u])


def spoken_forms(n: int) -> list[str]:
    """Ways a whole number under 1000 is commonly said aloud."""
    if not 0 <= n < 1000:
        return []
    if n < 100:
        return [_two_digits(n)]
    h, rest = divmod(n, 100)
    forms = []
    if rest == 0:
        forms += [f"{_UNIT_NAMES[h]} hundred"]
        if h == 1:
            forms.append("a hundred")
    else:
        base = f"{_UNIT_NAMES[h]} hundred"
        forms += [f"{base} and {_two_digits(rest)}", f"{base} {_two_digits(rest)}"]
        if h == 1:
            forms += [f"a hundred and {_two_digits(rest)}", f"a hundred {_two_digits(rest)}"]
        if rest >= 10:
            forms.append(f"{_UNIT_NAMES[h]} {_two_digits(rest)}")
        else:
            forms.append(f"{_UNIT_NAMES[h]} oh {_UNIT_NAMES[rest]}")
    return forms
