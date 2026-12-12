"""Pruebas del límite de la ventana de generación (spec 020, DEF-001 caso 2)."""

from datetime import datetime

import pytest

from iso8583sim.features.generation import (
    WINDOW_LIMIT,
    InvalidParameterError,
    build_card_pool,
    generate_transactions,
)
from iso8583sim.features.generation import __all__ as generation_all

POOL = build_card_pool(1, 5)


def test_window_limit_value_and_export():
    assert WINDOW_LIMIT == datetime(9999, 12, 31)
    assert "WINDOW_LIMIT" in generation_all


@pytest.mark.parametrize(
    ("start", "days"),
    [
        (datetime(9999, 12, 30), 1),
        (datetime(9999, 12, 1), 30),
        (datetime(9999, 12, 29), 2),
    ],
)
def test_last_valid_windows_generate(start, days):
    result = generate_transactions(POOL, 1, 5, start, days)
    assert len(result) == 5
    assert all(start <= tx.timestamp < WINDOW_LIMIT for tx in result)


@pytest.mark.parametrize(
    ("start", "days"),
    [
        (datetime(9999, 12, 31), 1),
        (datetime(9999, 12, 30), 2),
        (datetime(9999, 12, 1), 31),
    ],
)
def test_windows_past_the_limit_fail_on_days(start, days):
    with pytest.raises(InvalidParameterError) as info:
        generate_transactions(POOL, 1, 5, start, days)
    assert info.value.parameter == "days"
    assert str(info.value) == "la ventana debe terminar a más tardar el 9999-12-30"


@pytest.mark.parametrize("days", [0, 32, -1, True, 1.0, "3", None])
def test_invalid_days_keep_their_own_error(days):
    with pytest.raises(InvalidParameterError) as info:
        generate_transactions(POOL, 1, 5, datetime(9999, 12, 31), days)
    assert info.value.parameter == "days"
    assert "entre 1 y 31" in str(info.value)


@pytest.mark.parametrize(
    "start", [datetime(9999, 12, 30, 1), datetime(2026, 1, 1).date(), "9999-12-31", None]
)
def test_invalid_start_keeps_its_own_error(start):
    with pytest.raises(InvalidParameterError) as info:
        generate_transactions(POOL, 1, 5, start, 31)
    assert info.value.parameter == "start"


def test_earlier_checks_win_over_the_limit():
    with pytest.raises(InvalidParameterError) as info:
        generate_transactions(POOL, 1, 0, datetime(9999, 12, 31), 31)
    assert info.value.parameter == "count"
    with pytest.raises(InvalidParameterError) as info:
        generate_transactions((), 1, 5, datetime(9999, 12, 31), 31)
    assert info.value.parameter == "pool"
    with pytest.raises(InvalidParameterError) as info:
        generate_transactions(POOL, "1", 5, datetime(9999, 12, 31), 31)
    assert info.value.parameter == "seed"
