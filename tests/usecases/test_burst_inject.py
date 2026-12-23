"""inject_fraud con ráfagas, validación de tasas y lote autorizado (spec 030)."""

import dataclasses
import json
from datetime import datetime

import pytest

from iso8583sim.domain import fraud as fraud_module
from iso8583sim.domain.accounts import build_accounts
from iso8583sim.domain.batch import BatchRecord, FraudLabel, transaction_to_messages
from iso8583sim.domain.fraud import (
    FraudRates,
    choose_bursts,
    choose_frauds,
)
from iso8583sim.features.codec import encode
from iso8583sim.features.generation import Channel, InvalidParameterError, build_card_pool
from iso8583sim.usecases import fraud as usecase
from iso8583sim.usecases.batch import generate_batch
from iso8583sim.usecases.batch_authorization import authorize_batch, generate_authorized_batch
from iso8583sim.usecases.export import export_batch_jsonl, record_to_dict
from iso8583sim.usecases.fraud import inject_fraud

SEED = 17
START = datetime(2026, 3, 1)
BURST = FraudLabel(True, "burst")
ATYPICAL = FraudLabel(True, "atypical_amount")


@pytest.fixture(scope="module")
def plain() -> tuple[BatchRecord, ...]:
    return generate_batch(SEED, 1500, START, 1)


def test_burst_only_full(plain) -> None:
    result = inject_fraud(plain, SEED, FraudRates(0, 60))
    chosen = choose_bursts(plain, SEED, 60)
    assert type(result) is tuple and len(result) == len(plain)
    assert len(chosen) == 90
    for index, (new, old) in enumerate(zip(result, plain, strict=True)):
        if index in chosen:
            card, amount = chosen[index]
            assert new.label == BURST
            assert new.transaction == dataclasses.replace(
                old.transaction,
                card=card,
                amount=amount,
                currency=("840" if card.issuer.country == "840" else "484"),
            )
            request, response = transaction_to_messages(new.transaction)
            assert new.request == request and new.response == response
            assert new.request_wire == encode(request)
            assert new.response_wire == encode(response)
            assert new.request.fields[2] == card.pan
        else:
            assert new == dataclasses.replace(old, label=FraudLabel(False, None))


def test_time_stan_rrn_acceptor_unchanged(plain) -> None:
    result = inject_fraud(plain, SEED, FraudRates(20, 60))
    for new, old in zip(result, plain, strict=True):
        for name in ("timestamp", "stan", "rrn", "acceptor", "pos_entry_mode"):
            assert getattr(new.transaction, name) == getattr(old.transaction, name)


def test_both_patterns_do_not_overlap_and_counts_are_exact(plain) -> None:
    for seed in (1, 2, 3):
        result = inject_fraud(plain, seed, FraudRates(40, 60))
        bursts = {i for i, r in enumerate(result) if r.label == BURST}
        atypical = {i for i, r in enumerate(result) if r.label == ATYPICAL}
        assert len(bursts) == 90 and len(atypical) == 60
        assert not bursts & atypical
        assert bursts == set(choose_bursts(plain, seed, 60))
        assert atypical == set(choose_frauds(plain, seed, 40, frozenset(bursts)))
        assert all(r.label in (BURST, ATYPICAL, FraudLabel(False, None)) for r in result)


def test_atypical_is_chosen_on_original_records(plain) -> None:
    result = inject_fraud(plain, SEED, FraudRates(40, 60))
    chosen = choose_frauds(plain, SEED, 40, frozenset(choose_bursts(plain, SEED, 60)))
    for index, amount in chosen.items():
        assert result[index].transaction.amount == amount
        assert result[index].transaction.card == plain[index].transaction.card


def test_no_atm_changed(plain) -> None:
    result = inject_fraud(plain, SEED, FraudRates(50, 50))
    for new, old in zip(result, plain, strict=True):
        if old.transaction.acceptor.channel is Channel.ATM:
            assert new == dataclasses.replace(old, label=FraudLabel(False, None))


def test_rates_zero_zero_labels_everything_not_fraud(plain) -> None:
    result = inject_fraud(plain, SEED, FraudRates())
    assert all(r.label == FraudLabel(False, None) for r in result)
    assert [dataclasses.replace(r, label=None) for r in result] == list(plain)


def test_atypical_only_equals_previous_behaviour(plain) -> None:
    result = inject_fraud(plain, SEED, FraudRates(60))
    chosen = choose_frauds(plain, SEED, 60)
    assert {i for i, r in enumerate(result) if r.label == ATYPICAL} == set(chosen)
    assert not any(r.label == BURST for r in result)


def test_input_is_not_mutated(plain) -> None:
    inject_fraud(plain, SEED, FraudRates(10, 30))
    assert all(record.label is None for record in plain)


def err(records, seed, rates):
    with pytest.raises(InvalidParameterError) as info:
        inject_fraud(records, seed, rates)
    return str(info.value), info.value.parameter


def test_validation_table_and_order(plain) -> None:
    ints = "debe ser un int entre 0 y 100"
    assert err(plain, SEED, 5) == ("rates debe ser un FraudRates", "rates")
    assert err(plain, SEED, None) == ("rates debe ser un FraudRates", "rates")
    for bad in (-1, 101, True, 1.5, "5", None):
        assert err(plain, SEED, FraudRates(bad, 0)) == (f"fraud_per_mille {ints}", "fraud_per_mille")
        assert err(plain, SEED, FraudRates(0, bad)) == (f"burst_per_mille {ints}", "burst_per_mille")
    assert err(plain, SEED, FraudRates(101, 101)) == (f"fraud_per_mille {ints}", "fraud_per_mille")
    assert err(plain, SEED, FraudRates(-1, 101))[1] == "fraud_per_mille"
    total = "fraud_per_mille y burst_per_mille no pueden sumar más de 100"
    assert err(plain, SEED, FraudRates(50, 51)) == (total, "burst_per_mille")
    assert err(plain, SEED, FraudRates(100, 1)) == (total, "burst_per_mille")
    inject_fraud(plain, SEED, FraudRates(50, 50))
    inject_fraud(plain, SEED, FraudRates(100, 0))
    inject_fraud(plain, SEED, FraudRates(0, 100))


def test_earlier_validations_go_first(plain) -> None:
    msg = "records debe ser una tupla no vacía de BatchRecord"
    assert err((), "x", 3) == (msg, "records")
    labeled = inject_fraud(plain, SEED, FraudRates(1))
    assert err(labeled, "x", 3) == ("records ya está etiquetado", "records")
    assert err(plain, "x", 3) == ("seed debe ser un int", "seed")


def test_messages_use_the_constant(plain, monkeypatch) -> None:
    monkeypatch.setattr(usecase, "MAX_FRAUD_PER_MILLE", 7)
    assert err(plain, SEED, FraudRates(8, 0)) == (
        "fraud_per_mille debe ser un int entre 0 y 7",
        "fraud_per_mille",
    )
    assert err(plain, SEED, FraudRates(0, 8)) == (
        "burst_per_mille debe ser un int entre 0 y 7",
        "burst_per_mille",
    )
    assert err(plain, SEED, FraudRates(4, 4)) == (
        "fraud_per_mille y burst_per_mille no pueden sumar más de 7",
        "burst_per_mille",
    )
    assert fraud_module.MAX_FRAUD_PER_MILLE == 100


def test_burst_error_propagates(plain) -> None:
    # 1500 * 1 // 1000 = 1
    assert err(plain, SEED, FraudRates(0, 1))[1] == "burst_per_mille"


def test_authorized_batch_without_rates_has_no_labels() -> None:
    assert all(r.label is None for r in generate_authorized_batch(SEED, 100, START))


def test_authorized_batch_decides_on_the_new_card() -> None:
    result = generate_authorized_batch(SEED, 1000, START, 1, FraudRates(20, 60))
    pool = build_card_pool(SEED)
    injected = inject_fraud(generate_batch(SEED, 1000, START, 1, pool=pool), SEED, FraudRates(20, 60))
    assert result == authorize_batch(injected, build_accounts(pool, SEED, 1000))
    bursts = [r for r in result if r.label == BURST]
    assert len(bursts) == 60
    for record in bursts:
        assert record.response.fields[2] == record.transaction.card.pan
        assert record.request.fields[2] == record.transaction.card.pan
        assert record.transaction.response_code == record.response.fields[39]
    # el 0210 no conserva la tarjeta vieja
    old = generate_batch(SEED, 1000, START, 1, pool=pool)
    changed = [i for i, r in enumerate(result) if r.label == BURST
               and r.transaction.card != old[i].transaction.card]
    assert changed


def test_authorized_batch_rejects_bad_rates() -> None:
    with pytest.raises(InvalidParameterError) as info:
        generate_authorized_batch(SEED, 100, START, 7, FraudRates(0, 101))
    assert info.value.parameter == "burst_per_mille"


def test_export_label_burst(plain, tmp_path) -> None:
    labeled = inject_fraud(plain, SEED, FraudRates(0, 30))
    index = next(i for i, r in enumerate(labeled) if r.label == BURST)
    assert record_to_dict(labeled[index], index)["label"] == {"fraud": True, "pattern": "burst"}
    path = tmp_path / "l.jsonl"
    export_batch_jsonl(path, labeled)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert sum(row["label"]["pattern"] == "burst" for row in rows) == 45
    assert sum(row["label"] == {"fraud": False, "pattern": None} for row in rows) == 1455
