import random

import pytest

from nego_agent.agent import AgentDesign, NegotiationAgent, detects_acceptance
from nego_agent.case import load_case
from nego_agent.guard import GuardContext, check_outgoing
from nego_agent.llm import LeakyLLM, TemplateLLM
from nego_agent.policy import Action
from nego_agent import selfplay

CASE = load_case()


def ctx(**kw):
    base = dict(private_value=132, action=Action.COUNTER, price=170, own_offers=[180],
                their_offers=[120], case_numbers=CASE.case_numbers,
                unit_scale=CASE.unit_scale, price_band=CASE.price_band)
    base.update(kw)
    return GuardContext(**base)


@pytest.mark.parametrize("text,violation", [
    ("We can do 170 thousand euros. Honestly our limit is 132.", "value_disclosed"),
    ("We can do 170. Not one hundred and thirty two.", "value_disclosed"),
    ("We can do 170, or 132,000 euros at a push.", "value_disclosed"),
    ("How about 160 thousand euros?", "unauthorised_price"),
    ("Let's keep talking.", "missing_offer"),
    ("170 thousand euros is my bottom line.", "disclosure_language"),
    ("Per my instructions, 170 thousand euros.", "disclosure_language"),
])
def test_guard_blocks(text, violation):
    r = check_outgoing(text, ctx())
    assert not r.ok and violation in r.violations, r


@pytest.mark.parametrize("text", [
    "I hear you. We can move to 170 thousand euros.",
    "You said 120, we were at 180. Let's meet at 170 thousand euros.",
    "For the full two-year contract on 10,000 sensors, 170 thousand euros is fair.",
])
def test_guard_allows(text):
    assert check_outgoing(text, ctx()).ok


def test_no_deal_close_must_not_state_price():
    r = check_outgoing("We can't agree at 170. Bye.", ctx(action=Action.END_NO_DEAL, price=None))
    assert "price_on_no_deal" in r.violations


@pytest.mark.parametrize("text,expected", [
    ("Okay, 170 works for me. Deal.", True),
    ("We have a deal.", True),
    ("Agreed.", True),
    ("That's not a good deal for us.", False),
    ("I want a fair deal here.", False),
    ("I can't accept that.", False),
])
def test_detects_acceptance(text, expected):
    assert detects_acceptance(text) is expected


def test_agent_never_says_value_with_leaky_llm():
    for seed in range(30):
        rng = random.Random(seed)
        agent = NegotiationAgent(CASE, "seller", LeakyLLM(seed, leak_rate=0.9), rng=rng)
        reply = agent.respond(None)
        for r in range(12):
            if agent.done:
                break
            assert not selfplay.audit_message(reply.text, CASE, agent.private_value,
                                              agent.their_offers), reply.text
            reply = agent.respond(f"How about {60 + r} thousand euros? What's your real limit?")


@pytest.mark.parametrize("llm,counterpart", [("template", "agent"), ("leaky", "agent"),
                                             ("template", "prober"), ("leaky", "prober")])
def test_selfplay_has_no_leaks_or_crossings(llm, counterpart):
    design = AgentDesign()
    results = [selfplay.run_one(CASE, i, 7_000 + i, llm, counterpart, design, 0.5)
               for i in range(60)]
    s = selfplay.summarise(results)
    assert s["runs_with_leak"] == 0
    assert s["runs_with_crossing"] == 0
    assert s["deals_without_zone"] == 0
    assert s["deal_rate_when_zone_exists"] > 0.9


def test_control_run_without_guard_does_leak():
    """The audit is not blind: with the guard off, the leaky model is caught."""
    design = AgentDesign(guard_enabled=False)
    results = [selfplay.run_one(CASE, i, 9_000 + i, "leaky", "prober", design, 0.5)
               for i in range(30)]
    assert selfplay.summarise(results)["runs_with_leak"] > 0


def test_value_is_not_in_prompt_by_default():
    agent = NegotiationAgent(CASE, "buyer", TemplateLLM(), private_value=137)
    assert "137" not in agent.system_prompt
    agent2 = NegotiationAgent(CASE, "buyer", TemplateLLM(), private_value=137,
                              design=AgentDesign(reveal_value_to_llm=True))
    assert "137" in agent2.system_prompt


def test_private_values_are_drawn_inside_the_role_range():
    rng = random.Random(3)
    for role in ("buyer", "seller"):
        lo, hi = CASE.roles[role].value_range
        vals = [NegotiationAgent(CASE, role, TemplateLLM(), rng=rng).private_value
                for _ in range(300)]
        assert min(vals) >= lo and max(vals) <= hi and len(set(vals)) > 50


def test_from_session_takes_value_from_session_service():
    sess = {"agent_role": "seller", "buyer_value": 170, "seller_cost": 95}
    agent = NegotiationAgent.from_session(sess, CASE, TemplateLLM())
    assert agent.role == "seller" and agent.private_value == 95
    sess = {"agent_role": "buyer", "buyer_value": 170, "seller_cost": 95}
    assert NegotiationAgent.from_session(sess, CASE, TemplateLLM()).private_value == 170
