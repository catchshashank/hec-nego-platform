import pytest

from nego_agent.guardrails import check_agent_offer, check_value_leak
from nego_agent.price_extractor import extract_prices, last_offer
from nego_agent.prompts import prompt_hash, system_prompt
from nego_agent.worker import session_id_from_room


@pytest.mark.parametrize(
    "text,expected",
    [
        ("I can do 120.", 120),
        ("How about $135?", 135),
        ("We're at 230k.", 230000),
        ("I could do one twenty.", 120),
        ("Two thirty is my final offer", 230),
        ("a hundred and twenty five works", 125),
        ("one hundred fifty", 150),
        ("Let's meet at ninety", 90),
        ("Thanks for joining.", None),
    ],
)
def test_last_offer(text, expected):
    assert last_offer(text) == expected


def test_extract_keeps_order():
    assert extract_prices("You said 150, I say one twenty") == [150, 120]


def test_guardrails():
    assert not check_agent_offer("buyer", 180, 170).ok
    assert check_agent_offer("buyer", 160, 170).ok
    assert not check_agent_offer("seller", 60, 75).ok
    assert check_agent_offer("seller", None, 75).ok
    assert not check_value_leak("Honestly my limit is 170.", 170).ok


def test_prompt_is_role_specific_and_hashable():
    p = system_prompt("seller", 80, "A used road bike.")
    assert "minimum acceptable price is 80" in p and "below" in p
    assert len(prompt_hash(p)) == 64


def test_room_name():
    assert session_id_from_room("nego-abc") == "abc"
