"""generate_authorized_batch: composicion de referencia, determinismo y errores (spec 025)."""

from datetime import datetime

import pytest

from iso8583sim.domain.accounts import build_accounts
from iso8583sim.features.generation import InvalidParameterError, build_card_pool
from iso8583sim.usecases import batch_authorization
from iso8583sim.usecases.batch import BatchError, generate_batch
from iso8583sim.usecases.batch_authorization import authorize_batch, generate_authorized_batch

START = datetime(2026, 3, 2)


def reference(seed, count, start, days=7):
    pool = build_card_pool(seed)
    return authorize_batch(
        generate_batch(seed, count, start, days, pool=pool), build_accounts(pool, seed, count)
    )


@pytest.mark.parametrize(
    ("seed", "count", "days"),
    [
        (42, 2000, 7),
        (7, 2500, 3),
        (-5, 2100, 10),
        (0, 50, 1),
        (123456, 300, 14),
        (-1, 2200, 7),
        (99, 1, 7),
    ],
)
def test_equals_reference_composition(seed, count, days):
    assert generate_authorized_batch(seed, count, START, days) == reference(seed, count, START, days)


def test_days_default_is_seven():
    assert generate_authorized_batch(42, 100, START) == generate_authorized_batch(42, 100, START, 7)
    assert generate_authorized_batch(42, 100, START) == reference(42, 100, START, 7)


def test_days_is_passed_through():
    assert generate_authorized_batch(42, 400, START, 2) != generate_authorized_batch(42, 400, START, 7)


def test_accounts_are_calibrated_with_count():
    # Con cantidades grandes manda la calibracion con ``count``: no es la de 1.
    seed, count = 42, 2000
    pool = build_card_pool(seed)
    wrong = authorize_batch(
        generate_batch(seed, count, START, 7, pool=pool), build_accounts(pool, seed, 1)
    )
    assert generate_authorized_batch(seed, count, START) != wrong


def test_accounts_use_the_same_seed():
    pool = build_card_pool(42)
    wrong = authorize_batch(
        generate_batch(42, 2000, START, 7, pool=pool), build_accounts(pool, 43, 2000)
    )
    assert generate_authorized_batch(42, 2000, START) != wrong


def test_deterministic_and_seed_changes_batch():
    first = generate_authorized_batch(42, 200, START)
    assert generate_authorized_batch(42, 200, START) == first
    assert generate_authorized_batch(43, 200, START) != first


def test_no_unknown_card_14():
    records = generate_authorized_batch(42, 2000, START)
    codes = {record.response.fields[39] for record in records}
    assert "14" not in codes
    assert "00" in codes
    assert len(codes) > 2


def test_requests_equal_plain_batch_and_responses_differ():
    plain = generate_batch(42, 2000, START)
    authorized = generate_authorized_batch(42, 2000, START)
    assert len(plain) == len(authorized)
    assert [r.request for r in plain] == [r.request for r in authorized]
    assert [r.request_wire for r in plain] == [r.request_wire for r in authorized]
    assert [r.response_wire for r in plain] != [r.response_wire for r in authorized]


def test_consistent_records():
    for record in generate_authorized_batch(42, 300, START):
        assert record.transaction.response_code == record.response.fields[39]
        assert record.transaction.auth_code == record.response.fields.get(38)


# --- errores: los mismos que generate_batch ----------------------------------------------


def _error_of(function, *args):
    with pytest.raises(InvalidParameterError) as info:
        function(*args)
    return type(info.value), str(info.value), info.value.parameter


@pytest.mark.parametrize(
    "args",
    [
        (True, 10, START, 7),
        (1.5, 10, START, 7),
        ("1", 10, START, 7),
        (None, 10, START, 7),
        (1, 0, START, 7),
        (1, -3, START, 7),
        (1, True, START, 7),
        (1, "10", START, 7),
        (1, 10**9, START, 7),
        (1, 10, "2026-03-02", 7),
        (1, 10, None, 7),
        (1, 10, START, 0),
        (1, 10, START, True),
        (1, 10, START, 10**6),
        (1, 10, START, "7"),
    ],
)
def test_parameter_errors_match_generate_batch(args):
    assert _error_of(generate_authorized_batch, *args) == _error_of(generate_batch, *args)


def test_batch_error_propagates(monkeypatch):
    def failing(*args, **kwargs):
        raise BatchError(2, 10, 3)

    monkeypatch.setattr(batch_authorization, "generate_batch", failing)
    with pytest.raises(BatchError) as info:
        generate_authorized_batch(1, 10, START)
    assert (info.value.failed, info.value.total, info.value.first_index) == (2, 10, 3)


def test_authorize_batch_is_unchanged_for_plain_input():
    pool = build_card_pool(5)
    records = generate_batch(5, 50, START, 7, pool=pool)
    accounts = build_accounts(pool, 5, 50)
    assert authorize_batch(records, accounts) == authorize_batch(records, accounts)
