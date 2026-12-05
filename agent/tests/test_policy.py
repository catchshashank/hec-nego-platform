import pytest

from nego_agent.policy import Action, PolicyParams, PricePolicy

BAND = (20, 400)


@pytest.mark.parametrize("role,value", [("seller", 80), ("seller", 150), ("buyer", 100), ("buyer", 190)])
def test_offers_never_cross_value_and_never_go_backward(role, value):
    pol = PricePolicy(role, value, PolicyParams(), BAND)
    sign = 1 if role == "seller" else -1
    # counterpart sits far away and never moves into acceptable range
    their = value - sign * 100
    prices = []
    for r in range(15):
        d = pol.decide(r, their, False, any_offer_from_them=True)
        if d.action == Action.END_NO_DEAL:
            break
        prices.append(d.price)
        assert sign * (d.price - value) >= PolicyParams().min_margin
    assert all(sign * (b - a) <= 0 for a, b in zip(prices, prices[1:]))
    assert prices[-1] == value + sign * PolicyParams().min_margin


def test_holds_without_counteroffer():
    pol = PricePolicy("seller", 100, PolicyParams(), BAND)
    first = pol.decide(0, None, False, False)
    assert first.action == Action.OPEN
    for r in range(1, 5):
        d = pol.decide(r, None, False, False)
        assert d.action == Action.HOLD and d.price == first.price


def test_accepts_good_offer_and_rejects_below_limit():
    pol = PricePolicy("seller", 100, PolicyParams(), BAND)
    pol.decide(0, None, False, False)
    assert pol.decide(1, 101, False, True).action != Action.ACCEPT  # inside min margin
    d = pol.decide(2, 170, False, True)
    assert d.action == Action.ACCEPT and d.price == 170


def test_confirm_when_they_accept():
    pol = PricePolicy("buyer", 150, PolicyParams(), BAND)
    o = pol.decide(0, None, False, False)
    d = pol.decide(1, None, True, False)
    assert d.action == Action.CONFIRM and d.price == o.price


def test_step_cap_limits_a_single_concession():
    pol = PricePolicy("buyer", 150, PolicyParams(), BAND)
    o = pol.decide(0, None, False, False, progress=0.0)
    d = pol.decide(1, 300, False, True, progress=1.0)
    assert d.price == o.price + PolicyParams().max_step


def test_time_based_progress_reaches_limit():
    pol = PricePolicy("buyer", 150, PolicyParams(max_step=1000), BAND)
    pol.decide(0, None, False, False, progress=0.0)
    d = pol.decide(1, 300, False, True, progress=1.0)
    assert d.price == 148
    assert pol.decide(2, 300, False, True, progress=1.01).action == Action.END_NO_DEAL
