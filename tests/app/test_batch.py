"""Pruebas del lote de mensajes ISO 8583 (composición de generación y códec)."""

import dataclasses
import hashlib
import os
import statistics
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import iso8583sim.app.batch as batch_module
from iso8583sim.app.batch import (
    BatchError,
    BatchRecord,
    generate_batch,
    transaction_to_messages,
)
from iso8583sim.features.codec import CodecError, Message, decode, encode
from iso8583sim.features.generation import (
    ISSUERS,
    MAX_BATCH_SIZE,
    MAX_WINDOW_DAYS,
    Acceptor,
    Card,
    Channel,
    InvalidParameterError,
    Transaction,
    build_card_pool,
    generate_transactions,
    is_synthetic_pan,
)

START = datetime(2026, 3, 2)
BIG_COUNT = 20_000


@pytest.fixture(scope="module")
def big_batch():
    return generate_batch(1, BIG_COUNT, START)


def _digest(records):
    h = hashlib.sha256()
    for record in records:
        h.update(record.request_wire)
        h.update(record.response_wire)
    return h.hexdigest()


# --- literales para el mapeo -------------------------------------------------------------

CARD = Card(pan="9999990012345670", issuer=ISSUERS[0], activity=1.0)
POS = Acceptor(Channel.POS, "MER000000000001", "T0000001", "40000000001", "5411")
ATM = Acceptor(Channel.ATM, "ATM000000000002", "A0000002", "40000000002", "6011")
ECOM = Acceptor(Channel.ECOM, "WEB000000000003", "W0000003", "40000000003", "5964")


def _tx(**overrides):
    base = {
        "timestamp": datetime(2026, 3, 2, 9, 5, 7),
        "card": CARD,
        "acceptor": POS,
        "amount": 12345,
        "currency": "840",
        "processing_code": "000000",
        "pos_entry_mode": "051",
        "pos_condition_code": "00",
        "stan": "000007",
        "rrn": "606209000007",
        "response_code": "00",
        "auth_code": "123456",
    }
    base.update(overrides)
    return Transaction(**base)


# --- a. contrato -------------------------------------------------------------------------


def test_contract_types(big_batch):
    assert type(big_batch) is tuple
    assert len(big_batch) == BIG_COUNT
    record = big_batch[0]
    assert type(record) is BatchRecord
    assert type(record.transaction) is Transaction
    assert type(record.request) is Message
    assert type(record.response) is Message
    assert type(record.request_wire) is bytes
    assert type(record.response_wire) is bytes
    assert record.request.mti == "0200"
    assert record.response.mti == "0210"


def test_batch_record_field_order_and_immutability(big_batch):
    names = [f.name for f in dataclasses.fields(BatchRecord)]
    assert names == ["transaction", "request", "response", "request_wire", "response_wire"]
    with pytest.raises(dataclasses.FrozenInstanceError):
        big_batch[0].request_wire = b""  # type: ignore[misc]


def test_batch_error_attributes():
    error = BatchError(2, 5, 1)
    assert (error.failed, error.total, error.first_index) == (2, 5, 1)
    assert isinstance(error, Exception)
    assert str(error)


def test_transaction_to_messages_returns_pair():
    result = transaction_to_messages(_tx())
    assert type(result) is tuple
    assert len(result) == 2


# --- b. mapeo con literales --------------------------------------------------------------


def test_mapping_pos_approved():
    request, response = transaction_to_messages(_tx())
    common = {
        2: "9999990012345670",
        3: "000000",
        4: "000000012345",
        7: "0302090507",
        11: "000007",
        12: "090507",
        13: "0302",
        32: "40000000001",
        37: "606209000007",
        41: "T0000001",
        42: "MER000000000001",
        49: "840",
    }
    assert request == Message("0200", {**common, 18: "5411", 22: "051", 25: "00"})
    assert response == Message("0210", {**common, 38: "123456", 39: "00"})


def test_mapping_pos_declined_at_year_end():
    tx = _tx(
        timestamp=datetime(2026, 12, 31, 23, 59, 59),
        amount=500,
        response_code="51",
        auth_code=None,
        stan="000100",
        rrn="636523000100",
    )
    request, response = transaction_to_messages(tx)
    common = {
        2: "9999990012345670",
        3: "000000",
        4: "000000000500",
        7: "1231235959",
        11: "000100",
        12: "235959",
        13: "1231",
        32: "40000000001",
        37: "636523000100",
        41: "T0000001",
        42: "MER000000000001",
        49: "840",
    }
    assert request == Message("0200", {**common, 18: "5411", 22: "051", 25: "00"})
    assert response == Message("0210", {**common, 39: "51"})
    assert 38 not in response.fields


def test_mapping_atm():
    tx = _tx(
        acceptor=ATM,
        processing_code="010000",
        pos_entry_mode="051",
        pos_condition_code="00",
        currency="484",
        amount=200000,
    )
    request, response = transaction_to_messages(tx)
    common = {
        2: "9999990012345670",
        3: "010000",
        4: "000000200000",
        7: "0302090507",
        11: "000007",
        12: "090507",
        13: "0302",
        32: "40000000002",
        37: "606209000007",
        41: "A0000002",
        42: "ATM000000000002",
        49: "484",
    }
    assert request == Message("0200", {**common, 18: "6011", 22: "051", 25: "00"})
    assert response == Message("0210", {**common, 38: "123456", 39: "00"})


def test_mapping_ecom():
    tx = _tx(acceptor=ECOM, pos_entry_mode="010", pos_condition_code="59", amount=9)
    request, response = transaction_to_messages(tx)
    common = {
        2: "9999990012345670",
        3: "000000",
        4: "000000000009",
        7: "0302090507",
        11: "000007",
        12: "090507",
        13: "0302",
        32: "40000000003",
        37: "606209000007",
        41: "W0000003",
        42: "WEB000000000003",
        49: "840",
    }
    assert request == Message("0200", {**common, 18: "5964", 22: "010", 25: "59"})
    assert response == Message("0210", {**common, 38: "123456", 39: "00"})


@pytest.mark.parametrize("code", ["05", "51", "91"])
def test_de38_decided_by_response_code_not_by_auth_code(code):
    _, response = transaction_to_messages(_tx(response_code=code, auth_code="654321"))
    assert 38 not in response.fields
    assert response.fields[39] == code


def test_de38_present_when_approved():
    _, response = transaction_to_messages(_tx(response_code="00", auth_code="654321"))
    assert response.fields[38] == "654321"
    assert response.fields[39] == "00"


def test_exact_field_sets():
    request, response = transaction_to_messages(_tx())
    assert set(request.fields) == {2, 3, 4, 7, 11, 12, 13, 18, 22, 25, 32, 37, 41, 42, 49}
    assert set(response.fields) == {2, 3, 4, 7, 11, 12, 13, 32, 37, 38, 39, 41, 42, 49}
    _, declined = transaction_to_messages(_tx(response_code="05", auth_code=None))
    assert set(declined.fields) == {2, 3, 4, 7, 11, 12, 13, 32, 37, 39, 41, 42, 49}


def test_mapped_messages_are_accepted_by_the_codec():
    for tx in (_tx(), _tx(acceptor=ATM), _tx(response_code="91", auth_code=None)):
        for message in transaction_to_messages(tx):
            assert decode(encode(message)) == message


# --- c. ida y vuelta ---------------------------------------------------------------------


def test_round_trip_all_records(big_batch):
    for record in big_batch:
        assert decode(record.request_wire) == record.request
        assert decode(record.response_wire) == record.response
        assert encode(record.request) == record.request_wire
        assert encode(record.response) == record.response_wire


# --- d. coherencia con la transacción ----------------------------------------------------


def _ts7(ts):
    return "%02d%02d%02d%02d%02d" % (ts.month, ts.day, ts.hour, ts.minute, ts.second)


def test_coherence_with_transaction(big_batch):
    for index, record in enumerate(big_batch):
        tx = record.transaction
        ts = tx.timestamp
        req = record.request.fields
        res = record.response.fields
        assert req[2] == tx.card.pan
        assert req[3] == tx.processing_code
        assert req[4] == "%012d" % tx.amount
        assert req[7] == _ts7(ts)
        assert req[11] == tx.stan == "%06d" % (index + 1)
        assert req[12] == "%02d%02d%02d" % (ts.hour, ts.minute, ts.second)
        assert req[13] == "%02d%02d" % (ts.month, ts.day)
        assert req[18] == tx.acceptor.mcc
        assert req[22] == tx.pos_entry_mode
        assert req[25] == tx.pos_condition_code
        assert req[32] == tx.acceptor.acquirer_id
        assert req[37] == tx.rrn
        assert req[41] == tx.acceptor.terminal_id
        assert req[42] == tx.acceptor.merchant_id
        assert req[49] == tx.currency
        for de in (2, 3, 4, 7, 11, 12, 13, 32, 37, 41, 42, 49):
            assert res[de] == req[de]
        assert res[39] == tx.response_code
        if tx.response_code == "00":
            assert res[38] == tx.auth_code
        else:
            assert 38 not in res
        assert not {38, 39, 48} & set(req)
        assert not {18, 22, 25, 48} & set(res)


def test_batch_ordered_by_time(big_batch):
    stamps = [r.transaction.timestamp for r in big_batch]
    assert stamps == sorted(stamps)


def test_batch_has_both_currencies_and_response_kinds(big_batch):
    assert {r.request.fields[49] for r in big_batch} == {"840", "484"}
    assert {r.request.fields[3] for r in big_batch} == {"000000", "010000"}
    assert any(38 in r.response.fields for r in big_batch)
    assert any(38 not in r.response.fields for r in big_batch)


# --- e. reglas sobre los mensajes decodificados ------------------------------------------


def test_realism_rules_on_decoded_messages(big_batch):
    requests = [decode(r.request_wire) for r in big_batch]
    end = START + timedelta(days=7)
    amounts = []
    hours = []
    for message in requests:
        f = message.fields
        assert is_synthetic_pan(f[2])
        amount = int(f[4])
        assert amount > 0
        amounts.append(amount)
        assert f[49] in {"840", "484"}
        when = datetime(
            2026, int(f[13][:2]), int(f[13][2:]), int(f[12][:2]), int(f[12][2:4]), int(f[12][4:])
        )
        assert START <= when < end
        assert f[7] == f[13] + f[12]
        hours.append(int(f[12][:2]))
    assert statistics.median(amounts) < statistics.mean(amounts)
    daytime = sum(1 for h in hours if 6 <= h <= 21)
    assert daytime / len(hours) > 0.9
    assert len({m.fields[37] for m in requests}) == BIG_COUNT


# --- f. determinismo ---------------------------------------------------------------------

_SUBPROCESS_CODE = (
    "import hashlib, datetime\n"
    "from iso8583sim.app.batch import generate_batch\n"
    "h = hashlib.sha256()\n"
    "for r in generate_batch(5, 300, datetime.datetime(2026, 3, 2), 3):\n"
    "    h.update(r.request_wire)\n"
    "    h.update(r.response_wire)\n"
    "print(h.hexdigest())\n"
)


def test_same_arguments_same_bytes():
    assert _digest(generate_batch(3, 200, START, 2)) == _digest(generate_batch(3, 200, START, 2))


def test_other_seed_other_bytes():
    assert _digest(generate_batch(3, 200, START, 2)) != _digest(generate_batch(4, 200, START, 2))


def test_global_random_state_is_irrelevant():
    import random

    random.seed(1)
    first = _digest(generate_batch(3, 200, START, 2))
    random.seed(999)
    random.random()
    assert _digest(generate_batch(3, 200, START, 2)) == first


def test_same_digest_across_processes_and_hash_seeds():
    local = _digest(generate_batch(5, 300, START, 3))
    for hash_seed in ("0", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        result = subprocess.run(
            [sys.executable, "-c", _SUBPROCESS_CODE],
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        assert result.stdout.strip() == local


# --- g. parámetros -----------------------------------------------------------------------


def _parameter(**kwargs):
    args = {"seed": 1, "count": 1, "start": START, "days": 1}
    args.update(kwargs)
    with pytest.raises(InvalidParameterError) as info:
        generate_batch(**args)
    return info.value.parameter


@pytest.mark.parametrize("seed", [True, 1.0, "1", None])
def test_invalid_seed(seed):
    assert _parameter(seed=seed) == "seed"


@pytest.mark.parametrize("pool", [(), [CARD], (1,), (CARD, "x"), "abc"])
def test_invalid_pool(pool):
    assert _parameter(pool=pool) == "pool"


@pytest.mark.parametrize("count", [0, -1, MAX_BATCH_SIZE + 1, True, 1.0, "1"])
def test_invalid_count(count):
    assert _parameter(count=count) == "count"


@pytest.mark.parametrize(
    "start",
    [
        datetime(2026, 3, 2, 1),
        datetime(2026, 3, 2, tzinfo=timezone.utc),
        datetime(2026, 3, 2, 0, 0, 0, 1),
        "2026-03-02",
        None,
    ],
)
def test_invalid_start(start):
    assert _parameter(start=start) == "start"


@pytest.mark.parametrize("days", [0, MAX_WINDOW_DAYS + 1, True, 1.0, "1"])
def test_invalid_days(days):
    assert _parameter(days=days) == "days"


def test_validation_order():
    pool = build_card_pool(1, size=5)
    assert _parameter(seed=1.0, pool=(), count=0, start=None, days=0) == "seed"
    assert _parameter(pool=(), count=0, start=None, days=0) == "pool"
    assert _parameter(count=0, start=None, days=0, pool=pool) == "count"
    assert _parameter(start=None, days=0, pool=pool) == "start"
    assert _parameter(days=0, pool=pool) == "days"


def test_invalid_seed_wins_without_pool_too():
    assert _parameter(seed=1.5, count=0, start=None, days=0) == "seed"


def test_given_pool_is_used():
    pool = build_card_pool(77, size=10)
    records = generate_batch(1, 100, START, 2, pool=pool)
    assert {r.transaction.card.pan for r in records} <= {c.pan for c in pool}
    assert {r.request.fields[2] for r in records} <= {c.pan for c in pool}


def test_default_pool_comes_from_seed():
    for seed in (5, 6):
        pans = {c.pan for c in build_card_pool(seed)}
        records = generate_batch(seed, 300, START, 2)
        assert {r.request.fields[2] for r in records} <= pans
    pans_5 = {r.request.fields[2] for r in generate_batch(5, 300, START, 2)}
    pans_6 = {r.request.fields[2] for r in generate_batch(6, 300, START, 2)}
    assert pans_5 != pans_6


def test_limits_accepted():
    assert len(generate_batch(1, 1, START, 1)) == 1
    assert len(generate_batch(1, 5, START, MAX_WINDOW_DAYS)) == 5


def test_seed_drives_transactions_with_given_pool():
    pool = build_card_pool(77, size=10)
    records = generate_batch(9, 80, START, 3, pool=pool)
    assert tuple(r.transaction for r in records) == generate_transactions(pool, 9, 80, START, 3)
    other = generate_batch(10, 80, START, 3, pool=pool)
    assert _digest(records) != _digest(other)


# --- h. BatchError -----------------------------------------------------------------------

BAD_STANS = {"000003", "000006", "000010"}


def _tamper(message):
    return Message(message.mti, {**message.fields, 4: "000000000001"})


def _patched_decode(real, mti, stans):
    def fake(data):
        message = real(data)
        if message.mti == mti and message.fields[11] in stans:
            return _tamper(message)
        return message

    return fake


def test_batch_error_counts_altered_requests(monkeypatch):
    monkeypatch.setattr(batch_module, "decode", _patched_decode(decode, "0200", BAD_STANS))
    with pytest.raises(BatchError) as info:
        generate_batch(1, 12, START, 1)
    assert (info.value.failed, info.value.total, info.value.first_index) == (3, 12, 2)


def test_batch_error_counts_altered_response_once(monkeypatch):
    monkeypatch.setattr(batch_module, "decode", _patched_decode(decode, "0210", {"000005"}))
    with pytest.raises(BatchError) as info:
        generate_batch(1, 12, START, 1)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 12, 4)


def test_batch_error_counts_record_once_when_both_messages_fail(monkeypatch):
    def fake(data):
        message = decode(data)
        if message.fields[11] in BAD_STANS:
            return _tamper(message)
        return message

    monkeypatch.setattr(batch_module, "decode", fake)
    with pytest.raises(BatchError) as info:
        generate_batch(1, 12, START, 1)
    assert (info.value.failed, info.value.total, info.value.first_index) == (3, 12, 2)


def test_codec_error_from_encode_counts_as_failure(monkeypatch):
    def fake(message):
        if message.fields[11] in BAD_STANS:
            raise CodecError("simulado")
        return encode(message)

    monkeypatch.setattr(batch_module, "encode", fake)
    with pytest.raises(BatchError) as info:
        generate_batch(1, 12, START, 1)
    assert (info.value.failed, info.value.total, info.value.first_index) == (3, 12, 2)


def test_codec_error_from_decode_counts_as_failure(monkeypatch):
    def fake(data):
        message = decode(data)
        if message.mti == "0210" and message.fields[11] in BAD_STANS:
            raise CodecError("simulado")
        return message

    monkeypatch.setattr(batch_module, "decode", fake)
    with pytest.raises(BatchError) as info:
        generate_batch(1, 12, START, 1)
    assert (info.value.failed, info.value.total, info.value.first_index) == (3, 12, 2)


def test_other_exceptions_propagate(monkeypatch):
    def fake(message):
        raise RuntimeError("otro")

    monkeypatch.setattr(batch_module, "encode", fake)
    with pytest.raises(RuntimeError):
        generate_batch(1, 3, START, 1)


# --- i. propiedad ------------------------------------------------------------------------


@settings(max_examples=30, deadline=None)
@given(
    seed=st.integers(min_value=0, max_value=2**63 - 1),
    count=st.integers(min_value=1, max_value=40),
    days=st.integers(min_value=1, max_value=31),
)
def test_property_length_and_round_trip(seed, count, days):
    records = generate_batch(seed, count, START, days)
    assert len(records) == count
    for record in records:
        assert decode(record.request_wire) == record.request
        assert decode(record.response_wire) == record.response
