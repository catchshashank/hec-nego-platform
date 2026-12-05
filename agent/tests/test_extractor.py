import pytest

from nego_agent.extractor import extract_offer, parse_mentions, spoken_forms

BAND = (20, 400)


@pytest.mark.parametrize("text,expected", [
    ("How about 140?", 140),
    ("I can do 140,000 euros", 140),
    ("€140k for the lot", 140),
    ("140 thousand", 140),
    ("one hundred and forty five thousand euros", 145),
    ("a hundred forty", 140),
    ("we could go one forty", 140),
    ("two thirty five thousand", 235),
    ("okay one oh five", 105),
    ("hundred and fifty grand", 150),
    ("10,000 sensors over 2 years at 120", 120),
    ("Is your limit around 140 thousand euros? My offer is 120.", 120),
    ("It is 3 percent", None),
    ("Let's talk about the delivery schedule.", None),
])
def test_extract_offer(text, expected):
    assert extract_offer(text, 1000, BAND) == expected


def test_non_price_numbers_are_not_price_like():
    ms = parse_mentions("10,000 sensors, 2 years, 4 deliveries", 1000, BAND)
    assert ms and not any(m.price_like for m in ms)


def test_spoken_forms_round_trip():
    for n in (100, 105, 119, 140, 145, 199):
        for form in spoken_forms(n):
            assert extract_offer(f"how about {form}", 1000, BAND) == n, form
