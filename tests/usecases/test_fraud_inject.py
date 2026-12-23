"""inject_fraud, generate_authorized_batch con tasa y la etiqueta en la exportación (spec 029)."""

import dataclasses
import json
from datetime import datetime

import pytest

from iso8583sim.domain.batch import BatchRecord, FraudLabel, transaction_to_messages
from iso8583sim.domain.fraud import NOT_FRAUD, FraudRates, choose_frauds
from iso8583sim.features.codec import encode
from iso8583sim.features.generation import InvalidParameterError
from iso8583sim.usecases.batch import generate_batch
from iso8583sim.usecases.batch_authorization import generate_authorized_batch
from iso8583sim.usecases.export import export_batch_jsonl, record_to_dict
from iso8583sim.usecases.fraud import inject_fraud

SEED = 31
START = datetime(2026, 3, 1)


@pytest.fixture(scope="module")
def plain() -> tuple[BatchRecord, ...]:
    return generate_batch(SEED, 800, START)


def test_inject_fraud_full(plain) -> None:
    result = inject_fraud(plain, SEED, FraudRates(60))
    chosen = choose_frauds(plain, SEED, 60)
    assert type(result) is tuple and len(result) == len(plain)
    assert len(chosen) == 48
    for index, (new, old) in enumerate(zip(result, plain, strict=True)):
        if index in chosen:
            assert new.label == FraudLabel(True, "atypical_amount")
            assert new.transaction == dataclasses.replace(old.transaction, amount=chosen[index])
            request, response = transaction_to_messages(new.transaction)
            assert new.request == request and new.response == response
            assert new.request_wire == encode(request)
            assert new.response_wire == encode(response)
            assert new.request_wire != old.request_wire
            assert new.response_wire != old.response_wire
            assert new.request.fields[4] == f"{chosen[index]:012d}"
        else:
            assert new.label == NOT_FRAUD
            assert dataclasses.replace(new, label=None) == old


def test_input_is_not_mutated(plain) -> None:
    inject_fraud(plain, SEED, FraudRates(60))
    assert all(record.label is None for record in plain)


def test_rate_zero_labels_everything_not_fraud(plain) -> None:
    result = inject_fraud(plain, SEED, FraudRates(0))
    assert all(record.label == FraudLabel(False, None) for record in result)
    assert [dataclasses.replace(r, label=None) for r in result] == list(plain)


def test_validation_table_and_order(plain) -> None:
    def err(records, seed, per_mille):
        with pytest.raises(InvalidParameterError) as info:
            inject_fraud(records, seed, FraudRates(per_mille))
        return str(info.value), info.value.parameter

    msg = "records debe ser una tupla no vacía de BatchRecord"
    assert err(list(plain), SEED, 5) == (msg, "records")
    assert err((), SEED, 5) == (msg, "records")
    assert err((plain[0], "x"), SEED, 5) == (msg, "records")
    assert err(None, SEED, 5) == (msg, "records")
    labeled = (dataclasses.replace(plain[0], label=NOT_FRAUD),) + plain[1:]
    assert err(labeled, SEED, 5) == ("records ya está etiquetado", "records")
    assert err(labeled, "x", 1000) == ("records ya está etiquetado", "records")
    for bad_seed in (True, 1.0, "1", None):
        assert err(plain, bad_seed, 5) == ("seed debe ser un int", "seed")
    assert err(plain, "x", "y") == ("seed debe ser un int", "seed")
    for bad in (True, False, 1.0, "5", None, -1, 101):
        assert err(plain, SEED, bad) == (
            "fraud_per_mille debe ser un int entre 0 y 100",
            "fraud_per_mille",
        )
    inject_fraud(plain, SEED, FraudRates(100))  # el límite vale


def test_negative_seed_is_valid(plain) -> None:
    assert inject_fraud(plain, -5, FraudRates(10))


def test_authorized_batch_without_rate_has_no_labels() -> None:
    result = generate_authorized_batch(SEED, 300, START)
    assert all(record.label is None for record in result)
    assert result == generate_authorized_batch(SEED, 300, START, 7, None)


def test_authorized_batch_with_rate_zero_labels_not_fraud() -> None:
    base = generate_authorized_batch(SEED, 300, START)
    result = generate_authorized_batch(SEED, 300, START, 7, FraudRates(0))
    assert all(record.label == NOT_FRAUD for record in result)
    assert [dataclasses.replace(r, label=None) for r in result] == list(base)


def test_authorized_batch_injects_before_authorizing() -> None:
    result = generate_authorized_batch(SEED, 500, START, 7, FraudRates(80))
    chosen = choose_frauds(generate_batch(SEED, 500, START), SEED, 80)
    frauds = [i for i, r in enumerate(result) if r.label == FraudLabel(True, "atypical_amount")]
    assert frauds == sorted(chosen)
    for index in frauds:
        record = result[index]
        amount = f"{chosen[index]:012d}"
        assert record.transaction.amount == chosen[index]
        assert record.request.fields[4] == amount
        assert record.response.fields[4] == amount  # el 0210 no conserva el monto viejo
        assert record.request_wire == encode(record.request)
        assert record.response_wire == encode(record.response)
        assert record.response.fields[39] == record.transaction.response_code
    # el autorizador decidió sobre el monto nuevo: hay rechazos por fondos (51)
    assert any(result[i].response.fields[39] == "51" for i in frauds)
    # y lo hizo con el lote ya cambiado: igual a autorizar a mano el lote inyectado
    from iso8583sim.domain.accounts import build_accounts
    from iso8583sim.features.generation import build_card_pool
    from iso8583sim.usecases.batch_authorization import authorize_batch

    pool = build_card_pool(SEED)
    injected = inject_fraud(generate_batch(SEED, 500, START, 7, pool=pool), SEED, FraudRates(80))
    assert result == authorize_batch(injected, build_accounts(pool, SEED, 500))


def test_authorized_batch_rejects_bad_rate() -> None:
    with pytest.raises(InvalidParameterError) as info:
        generate_authorized_batch(SEED, 100, START, 7, FraudRates(101))
    assert info.value.parameter == "fraud_per_mille"


def test_export_label_null_and_object(plain, tmp_path) -> None:
    assert record_to_dict(plain[0], 0)["label"] is None
    labeled = inject_fraud(plain, SEED, FraudRates(100))
    fraud_index = next(i for i, r in enumerate(labeled) if r.label.fraud)
    normal_index = next(i for i, r in enumerate(labeled) if not r.label.fraud)
    assert record_to_dict(labeled[fraud_index], 0)["label"] == {
        "fraud": True,
        "pattern": "atypical_amount",
    }
    assert record_to_dict(labeled[normal_index], 0)["label"] == {"fraud": False, "pattern": None}
    assert list(record_to_dict(labeled[fraud_index], 0)["label"]) == ["fraud", "pattern"]
    path = tmp_path / "l.jsonl"
    export_batch_jsonl(path, labeled)
    lines = [json.loads(x) for x in path.read_text().splitlines()]
    assert lines[fraud_index]["label"] == {"fraud": True, "pattern": "atypical_amount"}
    assert lines[normal_index]["schema_version"] == 1
    assert '"label": {"fraud": true, "pattern": "atypical_amount"}' in path.read_text() or (
        '"label":{"fraud":true,"pattern":"atypical_amount"}' in path.read_text()
    )
