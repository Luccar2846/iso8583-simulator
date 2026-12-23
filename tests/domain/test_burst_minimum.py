"""El mínimo de una ráfaga sale de ``BURST_MIN_SIZE``, no de un literal (spec 031)."""

from datetime import datetime

import pytest

from iso8583sim.domain import fraud
from iso8583sim.domain.batch import BatchRecord
from iso8583sim.domain.fraud import choose_bursts
from iso8583sim.features.generation import InvalidParameterError
from iso8583sim.usecases.batch import generate_batch

START = datetime(2026, 3, 1)


@pytest.fixture(scope="module")
def records() -> tuple[BatchRecord, ...]:
    return generate_batch(3, 1000, START)


def _message(minimum: int, wanted: int) -> str:
    return f"una ráfaga necesita al menos {minimum} transacciones y la tasa da {wanted}"


@pytest.mark.parametrize("minimum", [2, 3, 4, 5])
def test_error_follows_the_constant(monkeypatch: pytest.MonkeyPatch, records, minimum: int) -> None:
    monkeypatch.setattr(fraud, "BURST_MIN_SIZE", minimum)
    for wanted in range(1, minimum):
        with pytest.raises(InvalidParameterError) as info:
            choose_bursts(records, 1, wanted)  # 1000 registros: per_mille = wanted
        assert str(info.value) == _message(minimum, wanted)
        assert info.value.parameter == "burst_per_mille"


def test_with_a_larger_minimum_three_is_an_error(monkeypatch: pytest.MonkeyPatch, records) -> None:
    monkeypatch.setattr(fraud, "BURST_MIN_SIZE", 4)
    with pytest.raises(InvalidParameterError) as info:
        choose_bursts(records, 1, 3)
    assert str(info.value) == _message(4, 3)


def test_with_a_smaller_minimum_two_is_no_longer_that_error(
    monkeypatch: pytest.MonkeyPatch, records
) -> None:
    monkeypatch.setattr(fraud, "BURST_MIN_SIZE", 2)
    monkeypatch.setattr(fraud, "BURST_MAX_SIZE", 5)
    assert len(choose_bursts(records, 1, 2)) == 2


@pytest.mark.parametrize("per_mille", [0])
def test_zero_is_not_an_error(records, per_mille: int) -> None:
    assert choose_bursts(records, 1, per_mille) == {}


def test_zero_is_not_an_error_with_a_larger_minimum(monkeypatch: pytest.MonkeyPatch, records) -> None:
    monkeypatch.setattr(fraud, "BURST_MIN_SIZE", 5)
    assert choose_bursts(records, 1, 0) == {}


def test_the_exact_minimum_is_valid(records) -> None:
    result = choose_bursts(records, 1, fraud.BURST_MIN_SIZE)
    assert len(result) == fraud.BURST_MIN_SIZE


def test_the_exact_minimum_follows_the_constant(monkeypatch: pytest.MonkeyPatch, records) -> None:
    monkeypatch.setattr(fraud, "BURST_MIN_SIZE", 4)
    assert len(choose_bursts(records, 1, 4)) == 4


