"""max_amount y usual_amount (spec 029): valores escritos a mano por moneda, canal y perfil."""

import dataclasses

import pytest

from iso8583sim.features.generation import (
    Channel,
    build_card_pool,
    max_amount,
    usual_amount,
)
import iso8583sim.features.generation as generation


def _card(country: str, factor: float):
    card = next(c for c in build_card_pool(42) if c.issuer.country == country)
    return dataclasses.replace(card, spend_factor=factor)


def test_max_amount_per_currency() -> None:
    assert max_amount("840") == 1_000_000
    assert max_amount("484") == 18_000_000


def test_max_amount_unknown_currency_is_key_error() -> None:
    with pytest.raises(KeyError):
        max_amount("978")


@pytest.mark.parametrize(
    ("country", "channel", "factor", "expected"),
    [
        ("840", Channel.POS, 1.0, 3000.0),
        ("840", Channel.ECOM, 1.0, 4500.0),
        ("484", Channel.POS, 1.0, 54000.0),
        ("484", Channel.ECOM, 1.0, 81000.0),
        ("840", Channel.POS, 2.0, 6000.0),
        ("840", Channel.ECOM, 0.5, 2250.0),
        ("484", Channel.POS, 2.0, 108000.0),
        ("484", Channel.ECOM, 0.5, 40500.0),
    ],
)
def test_usual_amount_by_currency_channel_and_profile(country, channel, factor, expected) -> None:
    assert usual_amount(_card(country, factor), channel) == pytest.approx(expected, rel=1e-12)


def test_usual_amount_multiplication_order_is_median_scale_factor() -> None:
    card = _card("484", 0.37)
    assert usual_amount(card, Channel.POS) == 3000 * 18 * 0.37


def test_usual_amount_atm_has_no_median() -> None:
    with pytest.raises(KeyError):
        usual_amount(_card("840", 1.0), Channel.ATM)


def test_both_functions_are_exported() -> None:
    assert "max_amount" in generation.__all__
    assert "usual_amount" in generation.__all__
