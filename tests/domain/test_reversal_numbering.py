"""``reversal_stan`` y ``attempt_moment`` (spec 028): valores escritos a mano."""

from datetime import datetime

import pytest

from iso8583sim.domain.reversals import attempt_moment, reversal_stan


@pytest.mark.parametrize(
    ("total", "position", "expected"),
    [
        (0, 0, "000001"),
        (1, 0, "000002"),
        (100, 5, "000106"),
        (999_997, 0, "999998"),
        (999_998, 0, "999999"),
        (999_999, 0, "000001"),
        (999_998, 1, "000001"),
        (999_998, 2, "000002"),
        (1_000_000, 0, "000002"),
        (2_500_000, 7, "500010"),
    ],
)
def test_reversal_stan_values(total: int, position: int, expected: str) -> None:
    assert reversal_stan(total, position) == expected


def test_reversal_stan_wraps_after_999999_to_000001() -> None:
    assert reversal_stan(999_998, 0) == "999999"
    assert reversal_stan(999_998, 1) == "000001"


def test_reversal_stan_depends_on_position_and_total() -> None:
    assert reversal_stan(10, 1) == reversal_stan(11, 0) == "000012"
    assert reversal_stan(10, 0) != reversal_stan(10, 1)


_START = datetime(2026, 3, 4, 5, 6, 7)


@pytest.mark.parametrize(
    ("cause", "attempt", "expected"),
    [
        ("void", 0, datetime(2026, 3, 4, 5, 7, 7)),
        ("void", 1, datetime(2026, 3, 4, 5, 7, 37)),
        ("void", 2, datetime(2026, 3, 4, 5, 8, 7)),
        ("void", 3, datetime(2026, 3, 4, 5, 8, 37)),
        ("timeout", 0, datetime(2026, 3, 4, 5, 6, 37)),
        ("timeout", 1, datetime(2026, 3, 4, 5, 7, 7)),
        ("timeout", 2, datetime(2026, 3, 4, 5, 7, 37)),
        ("timeout", 3, datetime(2026, 3, 4, 5, 8, 7)),
    ],
)
def test_attempt_moment_values(cause: str, attempt: int, expected: datetime) -> None:
    assert attempt_moment(_START, cause, attempt) == expected


def test_attempt_moment_crosses_midnight() -> None:
    last_second = datetime(2026, 1, 31, 23, 59, 30)
    assert attempt_moment(last_second, "void", 0) == datetime(2026, 2, 1, 0, 0, 30)
    assert attempt_moment(last_second, "timeout", 0) == datetime(2026, 2, 1, 0, 0, 0)
    assert attempt_moment(last_second, "timeout", 3) == datetime(2026, 2, 1, 0, 1, 30)
    assert attempt_moment(datetime(2026, 12, 31, 23, 59, 59), "void", 1) == datetime(
        2027, 1, 1, 0, 1, 29
    )


def test_attempt_moment_cause_matters() -> None:
    assert attempt_moment(_START, "void", 2) != attempt_moment(_START, "timeout", 2)


@pytest.mark.parametrize("cause", ["retry", "", "VOID", "other"])
def test_attempt_moment_unknown_cause_raises_key_error(cause: str) -> None:
    with pytest.raises(KeyError):
        attempt_moment(_START, cause, 0)
