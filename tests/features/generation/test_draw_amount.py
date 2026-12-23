"""draw_amount: el sorteo del monto de una compra POS o ECOM (spec 030)."""

import math
import random
from dataclasses import replace

import pytest

from iso8583sim.features.generation import (
    ECOM_MEDIAN,
    ECOM_SIGMA,
    MAX_AMOUNT,
    MIN_AMOUNT,
    POS_MEDIAN,
    POS_SIGMA,
    SPEND_SIGMA,
    Channel,
    build_card_pool,
    draw_amount,
)

POOL = build_card_pool(5)
USD = next(card for card in POOL if card.issuer.country == "840")
MXN = next(card for card in POOL if card.issuer.country == "484")


class FakeRng:
    """Registra las llamadas a lognormvariate y devuelve un valor fijo."""

    def __init__(self, value: float) -> None:
        self.value = value
        self.calls: list[tuple[float, float]] = []

    def lognormvariate(self, mu: float, sigma: float) -> float:
        self.calls.append((mu, sigma))
        return self.value


def card_with(base, factor):
    return replace(base, spend_factor=factor)


@pytest.mark.parametrize(
    ("channel", "median", "sigma"),
    [(Channel.POS, 3000, 1.0), (Channel.ECOM, 4500, 1.2)],
)
@pytest.mark.parametrize(("base", "scale"), [(USD, 1), (MXN, 18)])
@pytest.mark.parametrize("factor", [0.5, 1.0, 2.0])
def test_mu_and_sigma_by_hand(channel, median, sigma, base, scale, factor) -> None:
    rng = FakeRng(10_000.0)
    amount = draw_amount(rng, card_with(base, factor), channel)
    assert amount == 10_000
    assert len(rng.calls) == 1
    mu, within = rng.calls[0]
    assert mu == pytest.approx(math.log(median * scale * factor))
    assert within == pytest.approx(math.sqrt(sigma**2 - 0.36))


def test_constants_used_match_hand_values() -> None:
    assert (POS_MEDIAN, POS_SIGMA, ECOM_MEDIAN, ECOM_SIGMA, SPEND_SIGMA) == (3000, 1.0, 4500, 1.2, 0.6)
    assert (MIN_AMOUNT, MAX_AMOUNT) == (500, 1_000_000)


def test_rounds_to_nearest_integer() -> None:
    assert draw_amount(FakeRng(2500.4), card_with(USD, 1.0), Channel.POS) == 2500
    assert draw_amount(FakeRng(2500.6), card_with(USD, 1.0), Channel.POS) == 2501


def test_minimum_and_cap_by_currency() -> None:
    assert draw_amount(FakeRng(1.0), USD, Channel.POS) == MIN_AMOUNT
    assert draw_amount(FakeRng(1.0), MXN, Channel.ECOM) == MIN_AMOUNT
    assert draw_amount(FakeRng(1e12), USD, Channel.ECOM) == 1_000_000
    assert draw_amount(FakeRng(1e12), MXN, Channel.POS) == 18_000_000
    assert draw_amount(FakeRng(1_000_000.0), USD, Channel.POS) == 1_000_000
    assert draw_amount(FakeRng(1_000_000.0), MXN, Channel.POS) == 1_000_000


def test_atm_raises_key_error() -> None:
    with pytest.raises(KeyError):
        draw_amount(random.Random(1), USD, Channel.ATM)


def test_one_draw_with_real_rng_and_deterministic() -> None:
    first, second = random.Random(9), random.Random(9)
    assert draw_amount(first, USD, Channel.POS) == draw_amount(second, USD, Channel.POS)
    reference = random.Random(9)
    reference.lognormvariate(0.0, 1.0)
    assert first.random() == reference.random()
