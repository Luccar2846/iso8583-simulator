"""``generate_reversals`` usa las reglas del dominio y no repite su fórmula (spec 028).

Se sustituyen ``reversal_stan`` y ``attempt_moment`` en el módulo del caso de uso por otras con
valores reconocibles: si el STAN o la hora salen de una fórmula propia, no coinciden con ellas.
"""

from datetime import datetime, timedelta

import pytest

from iso8583sim.domain.reversals import attempt_moment, reversal_stan
from iso8583sim.usecases import reversals
from iso8583sim.usecases.batch import generate_batch
from iso8583sim.usecases.reversals import generate_reversals

_START = datetime(2026, 1, 30)
_COUNT = 300


@pytest.fixture(scope="module")
def records():
    return generate_batch(7, _COUNT, _START, 5)


def _install_fakes(monkeypatch: pytest.MonkeyPatch):
    stan_calls: list[tuple[int, int]] = []
    moment_calls: list[tuple[datetime, str, int]] = []

    def fake_stan(total: int, position: int) -> str:
        stan_calls.append((total, position))
        return f"9{position:05d}"

    def fake_moment(original: datetime, cause: str, attempt: int) -> datetime:
        moment_calls.append((original, cause, attempt))
        offset = (1 if cause == "timeout" else 2) * 1000 + attempt * 10
        return datetime(2031, 5, 6, 7, 8, 9) + timedelta(minutes=offset + len(moment_calls) % 7)

    monkeypatch.setattr(reversals, "reversal_stan", fake_stan)
    monkeypatch.setattr(reversals, "attempt_moment", fake_moment)
    return stan_calls, moment_calls


def _run(records):
    return generate_reversals(records, 3, 200, 300, 700)


def test_fixture_batch_has_voids_timeouts_and_retries(records) -> None:
    result = _run(records)
    causes = {item.cause for item in result}
    assert causes == {"void", "timeout", "retry"}
    assert {item.request.mti for item in result} == {"0400", "0401"}
    assert {item.request.fields[11] for item in result if item.cause == "retry"}


def test_stan_comes_from_reversal_stan_once_per_chain(
    monkeypatch: pytest.MonkeyPatch, records
) -> None:
    stan_calls, _ = _install_fakes(monkeypatch)
    result = _run(records)
    chains = [item for item in result if item.request.mti == "0400"]
    assert stan_calls == [(_COUNT, position) for position in range(len(chains))]
    seen: dict[int, str] = {}
    for item in result:
        seen.setdefault(item.original_index, item.request.fields[11])
        assert item.request.fields[11] == seen[item.original_index]
        if item.response is not None:
            assert item.response.fields[11] == item.request.fields[11]
    assert [seen[item.original_index] for item in chains] == [
        f"9{position:05d}" for position in range(len(chains))
    ]


def test_moments_come_from_attempt_moment_for_every_message(
    monkeypatch: pytest.MonkeyPatch, records
) -> None:
    _, moment_calls = _install_fakes(monkeypatch)
    result = _run(records)
    assert len(moment_calls) == len(result)
    expected_attempt = {}
    for item, (original, cause, attempt) in zip(result, moment_calls, strict=True):
        assert original == records[item.original_index].transaction.timestamp
        if item.request.mti == "0400":
            expected_attempt[item.original_index] = 0
            assert (cause, attempt) == (item.cause, 0)
        else:
            expected_attempt[item.original_index] += 1
            assert item.cause == "retry"
            assert cause in {"void", "timeout"}
            assert attempt == expected_attempt[item.original_index]
        assert item.timestamp.year == 2031
        fields = item.request.fields
        stamp = item.timestamp
        assert fields[7] == f"{stamp:%m%d%H%M%S}"
        assert fields[12] == f"{stamp:%H%M%S}"
        assert fields[13] == f"{stamp:%m%d}"


def test_retry_attempts_use_the_cause_of_the_original(
    monkeypatch: pytest.MonkeyPatch, records
) -> None:
    _, moment_calls = _install_fakes(monkeypatch)
    result = _run(records)
    original_cause: dict[int, str] = {}
    for item, (_, cause, _) in zip(result, moment_calls, strict=True):
        if item.request.mti == "0400":
            original_cause[item.original_index] = item.cause
        assert cause == original_cause[item.original_index]
    assert any(item.cause == "retry" for item in result)


def test_without_substitutes_values_follow_the_domain_rules(records) -> None:
    result = _run(records)
    chains = [item for item in result if item.request.mti == "0400"]
    for position, item in enumerate(chains):
        assert item.request.fields[11] == reversal_stan(_COUNT, position)
        original = records[item.original_index].transaction.timestamp
        assert item.timestamp == attempt_moment(original, item.cause, 0)
