"""Pruebas de la calibración de cuentas con el perfil de gasto de la tarjeta."""

import dataclasses
from datetime import datetime

import pytest

from iso8583sim.domain.accounts import (
    EXPECTED_TICKET,
    MIN_AVAILABLE,
    build_accounts,
)
from iso8583sim.features.generation import AMOUNT_SCALE, CURRENCY_BY_COUNTRY, build_card_pool
from iso8583sim.usecases.batch_authorization import generate_authorized_batch


def _scaled(pool, factor):
    return tuple(dataclasses.replace(c, spend_factor=c.spend_factor * factor) for c in pool)


def test_available_doubles_above_floor_and_other_fields_unchanged():
    pool = build_card_pool(8, 400)
    count = 100_000
    total = sum(c.activity for c in pool)
    base = build_accounts(pool, 8, count)
    double = build_accounts(_scaled(pool, 2), 8, count)
    above = 0
    for card, a, b in zip(pool, base, double, strict=True):
        assert dataclasses.replace(a, available=0) == dataclasses.replace(b, available=0)
        scale = AMOUNT_SCALE[CURRENCY_BY_COUNTRY[card.issuer.country]]
        expected = card.activity / total * count * EXPECTED_TICKET * scale * card.spend_factor
        if expected > MIN_AVAILABLE * scale:
            above += 1
            assert abs(b.available - 2 * a.available) <= 2
    assert above > 50


def test_floor_is_not_scaled_by_profile():
    pool = build_card_pool(4, 100)
    low = tuple(dataclasses.replace(c, spend_factor=0.1) for c in pool)
    high = tuple(dataclasses.replace(c, spend_factor=1.0) for c in pool)
    assert build_accounts(low, 4, 1) == build_accounts(high, 4, 1)


@pytest.mark.parametrize("seed", [31, 32, 33])
def test_rejection_51_rate_independent_of_profile(seed):
    records = generate_authorized_batch(seed, 20_000, datetime(2026, 3, 2), 7)
    high = [r for r in records if r.transaction.card.spend_factor >= 2]
    rest = [r for r in records if r.transaction.card.spend_factor < 2]
    assert high and rest
    for group in (high, rest):
        rate = sum(r.transaction.response_code == "51" for r in group) / len(group)
        assert rate <= 0.015
