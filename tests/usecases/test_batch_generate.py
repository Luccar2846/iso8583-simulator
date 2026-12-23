"""generate_batch: composicion, determinismo, validacion e ida y vuelta."""

import dataclasses
import os
import random
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from iso8583sim.usecases import batch
from iso8583sim.domain.batch import BatchRecord, transaction_to_messages
from iso8583sim.usecases.batch import BatchError, generate_batch
from iso8583sim.features.codec import CodecError, Message
from iso8583sim.features.codec import encode as real_encode
from iso8583sim.features.generation import (
    MAX_BATCH_SIZE,
    MAX_WINDOW_DAYS,
    InvalidParameterError,
    build_card_pool,
    generate_transactions,
)

START = datetime(2026, 3, 2)
SEED = 12345


# --- composicion -------------------------------------------------------------------------


def test_batch_has_two_messages_per_transaction_in_generation_order() -> None:
    pool = build_card_pool(SEED)
    batch_ = generate_batch(SEED, 300, START, pool=pool)
    transactions = generate_transactions(pool, SEED, 300, START)
    assert type(batch_) is tuple
    assert len(batch_) == 300
    assert [record.transaction for record in batch_] == list(transactions)
    for record in batch_:
        assert (record.request, record.response) == transaction_to_messages(record.transaction)


def test_wires_are_the_encoding_of_each_message() -> None:
    for record in generate_batch(SEED, 50, START):
        assert type(record.request_wire) is bytes
        assert type(record.response_wire) is bytes
        assert record.request_wire == real_encode(record.request)
        assert record.response_wire == real_encode(record.response)
        assert record.request_wire.startswith(b"0200")
        assert record.response_wire.startswith(b"0210")
        assert record.request_wire != record.response_wire


def test_de38_is_present_exactly_when_the_response_is_approved() -> None:
    records = generate_batch(SEED, 2000, START)
    codes = {record.transaction.response_code for record in records}
    assert "00" in codes
    assert len(codes) > 1
    for record in records:
        approved = record.transaction.response_code == "00"
        assert (38 in record.response.fields) is approved
        assert record.response.fields[39] == record.transaction.response_code


def test_record_is_frozen_with_the_documented_field_order() -> None:
    assert [f.name for f in dataclasses.fields(BatchRecord)] == [
        "transaction",
        "request",
        "response",
        "request_wire",
        "response_wire",
        "label",
    ]
    record = generate_batch(SEED, 1, START)[0]
    with pytest.raises(dataclasses.FrozenInstanceError):
        record.request_wire = b""  # type: ignore[misc]


def test_days_and_start_reach_the_generator() -> None:
    pool = build_card_pool(SEED)
    two_days = generate_batch(SEED, 200, START, days=2, pool=pool)
    assert [r.transaction for r in two_days] == list(
        generate_transactions(pool, SEED, 200, START, 2)
    )
    assert two_days != generate_batch(SEED, 200, START, pool=pool)
    later = generate_batch(SEED, 200, datetime(2026, 4, 6), days=2, pool=pool)
    assert [r.transaction for r in later] == list(
        generate_transactions(pool, SEED, 200, datetime(2026, 4, 6), 2)
    )


def test_count_reaches_the_generator() -> None:
    assert len(generate_batch(SEED, 1, START)) == 1
    assert len(generate_batch(SEED, 7, START)) == 7


# --- determinismo ------------------------------------------------------------------------


def test_same_arguments_same_batch() -> None:
    assert generate_batch(SEED, 100, START) == generate_batch(SEED, 100, START)


def test_global_random_state_is_irrelevant() -> None:
    random.seed(1)
    first = generate_batch(SEED, 100, START)
    random.seed(2)
    random.random()
    assert generate_batch(SEED, 100, START) == first


def test_default_pool_is_the_pool_built_from_the_seed() -> None:
    explicit = generate_batch(SEED, 100, START, pool=build_card_pool(SEED))
    assert generate_batch(SEED, 100, START) == explicit
    other_pool = generate_batch(SEED, 100, START, pool=build_card_pool(SEED + 1))
    assert other_pool != explicit


def test_seed_reaches_the_pool() -> None:
    pans_a = {r.transaction.card.pan for r in generate_batch(1, 300, START)}
    pans_b = {r.transaction.card.pan for r in generate_batch(2, 300, START)}
    assert pans_a != pans_b


def test_seed_reaches_the_transactions_with_a_fixed_pool() -> None:
    pool = build_card_pool(SEED)
    assert generate_batch(1, 100, START, pool=pool) != generate_batch(2, 100, START, pool=pool)


def test_same_digest_across_processes_with_different_hash_seeds() -> None:
    code = (
        "import datetime, hashlib;"
        "from iso8583sim.usecases.batch import generate_batch;"
        "b = generate_batch(7, 80, datetime.datetime(2026, 3, 2));"
        "h = hashlib.sha256(b''.join(r.request_wire + r.response_wire for r in b));"
        "print(h.hexdigest())"
    )
    digests = set()
    for hash_seed in ("0", "1", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        out = subprocess.run(
            [sys.executable, "-c", code],
            env=env,
            cwd=Path(__file__).parent,
            capture_output=True,
            text=True,
            check=True,
        )
        digests.add(out.stdout.strip())
    assert len(digests) == 1
    assert len(next(iter(digests))) == 64


# --- validacion --------------------------------------------------------------------------

BAD_INTS = [True, 1.0, "1", None]


def _error(**kwargs: object) -> InvalidParameterError:
    args: dict[str, object] = {"seed": SEED, "count": 5, "start": START}
    args.update(kwargs)
    with pytest.raises(InvalidParameterError) as info:
        generate_batch(**args)  # type: ignore[arg-type]
    return info.value


@pytest.mark.parametrize("bad", [True, False, 1.0, "1", None, b"1"])
def test_seed_must_be_an_exact_int(bad: object) -> None:
    assert _error(seed=bad).parameter == "seed"


@pytest.mark.parametrize("bad", [[], (), "x", 5, ["a"], (1,), (None,)])
def test_pool_must_be_a_non_empty_tuple_of_cards(bad: object) -> None:
    assert _error(pool=bad).parameter == "pool"


def test_pool_list_of_cards_is_rejected() -> None:
    assert _error(pool=list(build_card_pool(SEED, 5))).parameter == "pool"


@pytest.mark.parametrize("bad", [*BAD_INTS, 0, -1, MAX_BATCH_SIZE + 1])
def test_count_must_be_an_int_in_range(bad: object) -> None:
    assert _error(count=bad).parameter == "count"


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "2026-03-02",
        datetime(2026, 3, 2, 1),
        datetime(2026, 3, 2, 0, 1),
        datetime(2026, 3, 2, 0, 0, 1),
        datetime(2026, 3, 2, 0, 0, 0, 1),
    ],
)
def test_start_must_be_a_midnight_naive_datetime(bad: object) -> None:
    assert _error(start=bad).parameter == "start"


@pytest.mark.parametrize("bad", [*BAD_INTS, 0, -1, MAX_WINDOW_DAYS + 1])
def test_days_must_be_an_int_in_range(bad: object) -> None:
    assert _error(days=bad).parameter == "days"


def test_validation_order_is_fixed() -> None:
    assert _error(seed=True, pool=(), count=0, start=None, days=0).parameter == "seed"
    assert _error(pool=(), count=0, start=None, days=0).parameter == "pool"
    assert _error(count=0, start=None, days=0).parameter == "count"
    assert _error(start=None, days=0).parameter == "start"
    assert _error(days=0).parameter == "days"


def test_invalid_seed_wins_without_building_a_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("no debe construirse el pool con una semilla invalida")

    monkeypatch.setattr(batch, "build_card_pool", boom)
    assert _error(seed=1.5).parameter == "seed"


def test_boundary_values_are_accepted() -> None:
    assert len(generate_batch(SEED, 1, START, days=1)) == 1
    assert len(generate_batch(SEED, 3, START, days=MAX_WINDOW_DAYS)) == 3


# --- ida y vuelta ------------------------------------------------------------------------


def _drop_field_on(monkeypatch: pytest.MonkeyPatch, bad_wires: set[bytes]) -> list[bytes]:
    """Hace que decode devuelva un mensaje alterado para los bytes dados; registra las llamadas."""
    real_decode = batch.decode
    calls: list[bytes] = []

    def fake_decode(data: bytes) -> Message:
        calls.append(data)
        message = real_decode(data)
        if data in bad_wires:
            return Message(message.mti, {**message.fields, 11: "999999"})
        return message

    monkeypatch.setattr(batch, "decode", fake_decode)
    return calls


def _clean_wires() -> list[tuple[bytes, bytes]]:
    return [(r.request_wire, r.response_wire) for r in generate_batch(SEED, 5, START)]


def test_one_response_failing_reports_counts_and_first_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wires = _clean_wires()
    _drop_field_on(monkeypatch, {wires[2][1]})
    with pytest.raises(BatchError) as info:
        generate_batch(SEED, 5, START)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 5, 2)


def test_one_request_failing_is_detected() -> None:
    # sin monkeypatch de fixture: se parchea a mano para poder restaurar
    wires = _clean_wires()
    real_decode = batch.decode
    try:
        batch.decode = lambda data: (  # type: ignore[assignment]
            Message(real_decode(data).mti, {})
            if data == wires[0][0]
            else real_decode(data)
        )
        with pytest.raises(BatchError) as info:
            generate_batch(SEED, 5, START)
    finally:
        batch.decode = real_decode  # type: ignore[assignment]
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 5, 0)


def test_a_record_with_both_messages_failing_counts_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wires = _clean_wires()
    _drop_field_on(monkeypatch, {wires[3][0], wires[3][1]})
    with pytest.raises(BatchError) as info:
        generate_batch(SEED, 5, START)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 5, 3)


def test_all_records_are_processed_and_first_index_is_the_earliest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wires = _clean_wires()
    calls = _drop_field_on(monkeypatch, {wires[1][0], wires[3][1], wires[4][0]})
    with pytest.raises(BatchError) as info:
        generate_batch(SEED, 5, START)
    assert (info.value.failed, info.value.total, info.value.first_index) == (3, 5, 1)
    assert len(calls) == 10


def test_last_record_failing_alone_is_detected(monkeypatch: pytest.MonkeyPatch) -> None:
    wires = _clean_wires()
    _drop_field_on(monkeypatch, {wires[4][1]})
    with pytest.raises(BatchError) as info:
        generate_batch(SEED, 5, START)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 5, 4)


def test_a_different_mti_after_decoding_is_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    real_decode = batch.decode
    target = _clean_wires()[0][1]

    def fake_decode(data: bytes) -> Message:
        message = real_decode(data)
        return Message("0200", message.fields) if data == target else message

    monkeypatch.setattr(batch, "decode", fake_decode)
    with pytest.raises(BatchError) as info:
        generate_batch(SEED, 5, START)
    assert (info.value.failed, info.value.first_index) == (1, 0)


def test_an_encode_error_counts_as_a_failed_record(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_encode(message: Message) -> bytes:
        if message.mti == "0210" and message.fields[11] == "000003":
            raise CodecError("simulado", 11)
        return real_encode(message)

    monkeypatch.setattr(batch, "encode", fake_encode)
    with pytest.raises(BatchError) as info:
        generate_batch(SEED, 5, START)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 5, 2)


def test_a_decode_error_counts_as_a_failed_record(monkeypatch: pytest.MonkeyPatch) -> None:
    real_decode = batch.decode
    target = _clean_wires()[1][0]

    def fake_decode(data: bytes) -> Message:
        if data == target:
            raise CodecError("simulado")
        return real_decode(data)

    monkeypatch.setattr(batch, "decode", fake_decode)
    with pytest.raises(BatchError) as info:
        generate_batch(SEED, 5, START)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 5, 1)


def test_no_partial_batch_is_returned_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    wires = _clean_wires()
    _drop_field_on(monkeypatch, {wires[4][1]})
    with pytest.raises(BatchError):
        generate_batch(SEED, 5, START)


def test_batch_error_is_an_exception_with_the_documented_attributes() -> None:
    error = BatchError(2, 10, 3)
    assert isinstance(error, Exception)
    assert (error.failed, error.total, error.first_index) == (2, 10, 3)


def test_module_exposes_the_codec_names_for_substitution() -> None:
    assert callable(batch.encode)
    assert callable(batch.decode)


# --- reglas de codigo --------------------------------------------------------------------


def test_source_has_no_global_random_clock_or_feature_submodule_imports() -> None:
    source = Path(batch.__file__).read_text(encoding="utf-8")
    for forbidden in ("random.", "datetime.now", "datetime.utcnow", "datetime.today", "time.time"):
        assert forbidden not in source
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith(("from iso8583sim.features.", "import iso8583sim.features.")):
            parts = stripped.split()[1].split(".")
            assert len(parts) == 3, stripped
