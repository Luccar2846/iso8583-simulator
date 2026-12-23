"""Reglas del fraude por monto atípico (spec 029): modelo escrito aparte en la prueba."""

import dataclasses
import math
import random
from datetime import datetime

import pytest

from iso8583sim.domain import fraud
from iso8583sim.domain.batch import BatchRecord, FraudLabel, transaction_to_messages
from iso8583sim.domain.fraud import (
    ATYPICAL_AMOUNT,
    NOT_FRAUD,
    atypical_record,
    atypical_threshold,
    choose_frauds,
)
from iso8583sim.features.generation import Channel, InvalidParameterError, build_card_pool
from iso8583sim.usecases.batch import generate_batch

SEED = 77
START = datetime(2026, 3, 1)


@pytest.fixture(scope="module")
def records() -> tuple[BatchRecord, ...]:
    return generate_batch(SEED, 1000, START)


def _channel(record: BatchRecord) -> Channel:
    return record.transaction.acceptor.channel


def _habitual(record: BatchRecord) -> float:
    """Modelo propio de lo habitual: mediana del canal × escala × perfil."""
    tx = record.transaction
    median = {Channel.POS: 3000, Channel.ECOM: 4500}[_channel(record)]
    scale = {"840": 1, "484": 18}[tx.currency]
    return median * scale * tx.card.spend_factor


def _model(records, seed, per_mille):
    rng = random.Random(f"fraud:{seed}")
    eligible = [i for i, r in enumerate(records) if _channel(r) is not Channel.ATM]
    picked = sorted(rng.sample(eligible, len(records) * per_mille // 1000))
    out = {}
    for i in picked:
        ratio = math.exp(rng.uniform(math.log(10.0), math.log(30.0)))
        cap = {"840": 1_000_000, "484": 18_000_000}[records[i].transaction.currency]
        threshold = math.ceil(10 * _habitual(records[i]))
        out[i] = min(max(round(ratio * _habitual(records[i])), threshold), cap)
    return out


def test_constants() -> None:
    assert fraud.ATYPICAL_AMOUNT == "atypical_amount"
    assert fraud.ATYPICAL_MIN_RATIO == 10.0
    assert fraud.ATYPICAL_MAX_RATIO == 30.0
    assert fraud.MAX_FRAUD_PER_MILLE == 100
    assert NOT_FRAUD == FraudLabel(False, None)


@pytest.mark.parametrize("per_mille", [0, 1, 7, 50, 99, 100])
def test_choose_frauds_matches_the_model(records, per_mille) -> None:
    assert choose_frauds(records, SEED, per_mille) == _model(records, SEED, per_mille)


def test_count_is_floor_not_round(records) -> None:
    # 1000 * 1 // 1000 = 1; con 999 registros, 999 * 1 // 1000 = 0 (redondear daría 1)
    assert len(choose_frauds(records, SEED, 1)) == 1
    assert choose_frauds(records[:999], SEED, 1) == {}
    assert len(choose_frauds(records[:600], SEED, 5)) == 3  # 3.0 exacto
    assert len(choose_frauds(records[:599], SEED, 5)) == 2  # 2.995 hacia abajo


def test_only_pos_and_ecom_and_sorted_by_index(records) -> None:
    result = choose_frauds(records, SEED, 100)
    assert len(result) == 100
    assert list(result) == sorted(result)
    assert all(_channel(records[i]) is not Channel.ATM for i in result)


def test_seed_changes_the_choice(records) -> None:
    assert choose_frauds(records, SEED, 50) != choose_frauds(records, SEED + 1, 50)
    assert choose_frauds(records, SEED, 50) == choose_frauds(records, SEED, 50)


def test_independent_of_the_global_random_state(records) -> None:
    random.seed(1)
    first = choose_frauds(records, SEED, 50)
    random.seed(2)
    assert choose_frauds(records, SEED, 50) == first


def test_amounts_meet_threshold_ratio_and_cap(records) -> None:
    for index, amount in choose_frauds(records, SEED, 100).items():
        tx = records[index].transaction
        assert amount >= 10 * _habitual(records[index])
        assert amount <= {"840": 1_000_000, "484": 18_000_000}[tx.currency]
        assert amount >= atypical_threshold(tx)


def test_threshold_rounds_up_when_not_an_integer() -> None:
    card = dataclasses.replace(build_card_pool(42)[0], spend_factor=0.123457)
    record = generate_batch(42, 50, START)[0]
    tx = dataclasses.replace(
        record.transaction,
        card=card,
        acceptor=next(
            r.transaction.acceptor for r in generate_batch(42, 200, START) if _channel(r) is Channel.POS
        ),
    )
    exact = 10 * 3000 * {"840": 1, "484": 18}[card.issuer.country] * 0.123457
    assert exact != int(exact)
    assert atypical_threshold(tx) == int(exact) + 1


def test_rounding_never_goes_below_threshold(records, monkeypatch) -> None:
    monkeypatch.setattr(fraud, "ATYPICAL_MAX_RATIO", 10.0)
    result = choose_frauds(records, SEED, 100)
    assert result
    for index, amount in result.items():
        assert amount == atypical_threshold(records[index].transaction)


def test_cap_clamps_the_amount(records, monkeypatch) -> None:
    monkeypatch.setattr(fraud, "ATYPICAL_MIN_RATIO", 1e6)
    monkeypatch.setattr(fraud, "ATYPICAL_MAX_RATIO", 2e6)
    for index, amount in choose_frauds(records, SEED, 100).items():
        assert amount == {"840": 1_000_000, "484": 18_000_000}[records[index].transaction.currency]


def test_functions_read_constants_at_call_time(records, monkeypatch) -> None:
    monkeypatch.setattr(fraud, "ATYPICAL_MIN_RATIO", 20.0)
    monkeypatch.setattr(fraud, "ATYPICAL_MAX_RATIO", 20.0)
    for index, amount in choose_frauds(records, SEED, 100).items():
        cap = {"840": 1_000_000, "484": 18_000_000}[records[index].transaction.currency]
        assert amount == min(math.ceil(20 * _habitual(records[index])), cap)


def test_not_enough_eligible_records(records) -> None:
    atm = [r for r in records if _channel(r) is Channel.ATM][:20]
    pos = [r for r in records if _channel(r) is not Channel.ATM][:3]
    mixed = tuple(atm + pos)  # 23 registros; 100 por mil -> 2 fraudes, hay 3
    assert len(choose_frauds(mixed, SEED, 100)) == 2
    only_atm = tuple(atm)
    with pytest.raises(InvalidParameterError) as info:
        choose_frauds(only_atm, SEED, 100)
    assert str(info.value) == "no hay registros POS o ECOM para 2 fraudes (hay 0)"
    assert info.value.parameter == "fraud_per_mille"
    few = tuple(atm[:19] + pos[:1])  # 20 registros, 100 por mil = 2 fraudes, hay 1
    with pytest.raises(InvalidParameterError) as info:
        choose_frauds(few, SEED, 100)
    assert str(info.value) == "no hay registros POS o ECOM para 2 fraudes (hay 1)"


def test_atypical_record_changes_only_amount_messages_and_label(records) -> None:
    record = next(r for r in records if _channel(r) is Channel.POS)
    result = atypical_record(record, 123456)
    assert result.transaction == dataclasses.replace(record.transaction, amount=123456)
    request, response = transaction_to_messages(result.transaction)
    assert result.request == request and result.response == response
    assert result.request.fields[4] == "000000123456"
    assert result.response.fields[4] == "000000123456"
    assert result.label == FraudLabel(True, ATYPICAL_AMOUNT)
    assert result.request_wire is record.request_wire
    assert result.response_wire is record.response_wire
