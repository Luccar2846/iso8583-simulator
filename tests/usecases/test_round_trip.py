"""Ida y vuelta de los cuatro pasos del lote: un mensaje fallido, el paso y el recuento (spec 031).

Los fallos se simulan sustituyendo ``encode`` o ``decode`` en ``iso8583sim.usecases.batch``.
"""

from collections.abc import Callable
from datetime import datetime

import pytest

from iso8583sim.domain.accounts import build_accounts
from iso8583sim.domain.batch import BatchRecord
from iso8583sim.domain.fraud import FraudRates, choose_bursts, choose_frauds
from iso8583sim.features.codec import CodecError, Message
from iso8583sim.features.generation import build_card_pool
from iso8583sim.usecases import batch
from iso8583sim.usecases.batch import BatchError, generate_batch, round_trip
from iso8583sim.usecases.batch_authorization import authorize_batch
from iso8583sim.usecases.fraud import inject_fraud
from iso8583sim.usecases.reversals import generate_reversals

SEED = 31
COUNT = 400
START = datetime(2026, 3, 1)
RATES = FraudRates(60, 40)


@pytest.fixture(scope="module")
def plain() -> tuple[BatchRecord, ...]:
    return generate_batch(SEED, COUNT, START)


@pytest.fixture(scope="module")
def accounts():
    return build_accounts(build_card_pool(SEED), SEED, COUNT)


def _stan(records: tuple[BatchRecord, ...], index: int) -> str:
    return records[index].request.fields[11]


def _chosen(records: tuple[BatchRecord, ...]) -> list[int]:
    bursts = choose_bursts(records, SEED, RATES.burst)
    frauds = choose_frauds(records, SEED, RATES.atypical, frozenset(bursts))
    return sorted(set(bursts) | set(frauds))


def _break(
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    mtis: set[str],
    stans: set[str],
    seen: list[tuple[str, str]] | None = None,
) -> None:
    """``mode``: ``encode`` lanza ``CodecError``; ``decode`` devuelve otro mensaje."""
    real_encode, real_decode = batch.encode, batch.decode

    def bad(message: Message) -> bool:
        return message.mti in mtis and message.fields.get(11) in stans

    def fake_encode(message: Message) -> bytes:
        if seen is not None:
            seen.append((message.mti, message.fields.get(11, "")))
        if mode == "encode" and bad(message):
            raise CodecError("falla simulada")
        return real_encode(message)

    def fake_decode(data: bytes) -> Message:
        message = real_decode(data)
        if mode == "decode" and bad(message):
            return Message(message.mti, {})
        return message

    monkeypatch.setattr(batch, "encode", fake_encode)
    monkeypatch.setattr(batch, "decode", fake_decode)


def _fraud(records: tuple[BatchRecord, ...]):
    return inject_fraud(records, SEED, RATES)


def _auth(accounts):
    return lambda records: authorize_batch(records, accounts)


MODES = ["encode", "decode"]


# ---------- BatchError ----------


def test_batch_error_without_stage_keeps_the_old_message() -> None:
    error = BatchError(3, 500, 4)
    assert str(error) == "3 de 500 registros no hicieron la ida y vuelta (el primero, el índice 4)"
    assert error.stage is None


def test_batch_error_with_stage_appends_it() -> None:
    error = BatchError(3, 500, 4, "autorización")
    assert str(error) == (
        "3 de 500 registros no hicieron la ida y vuelta (el primero, el índice 4); paso: autorización"
    )
    assert (error.failed, error.total, error.first_index, error.stage) == (3, 500, 4, "autorización")


def test_round_trip_is_public_and_reports_ok_and_wire(plain) -> None:
    ok, wire = round_trip(plain[0].request)
    assert ok is True and wire == plain[0].request_wire


def test_round_trip_reports_a_codec_error(monkeypatch: pytest.MonkeyPatch, plain) -> None:
    _break(monkeypatch, "encode", {"0200"}, {_stan(plain, 0)})
    assert round_trip(plain[0].request) == (False, b"")


# ---------- cada paso dice el suyo ----------


def test_generation_stage(monkeypatch: pytest.MonkeyPatch) -> None:
    real = batch.encode

    def fake(message: Message) -> bytes:
        if message.mti == "0210" and message.fields[11] == "000003":
            raise CodecError("falla simulada")
        return real(message)

    monkeypatch.setattr(batch, "encode", fake)
    with pytest.raises(BatchError) as info:
        generate_batch(SEED, 20, START)
    assert info.value.stage == "generación"
    assert str(info.value).endswith("; paso: generación")


@pytest.mark.parametrize("mode", MODES)
def test_fraud_stage(monkeypatch: pytest.MonkeyPatch, plain, mode: str) -> None:
    chosen = _chosen(plain)
    _break(monkeypatch, mode, {"0200"}, {_stan(plain, chosen[0])})
    with pytest.raises(BatchError) as info:
        _fraud(plain)
    assert info.value.stage == "fraude"
    assert str(info.value) == (
        f"1 de {COUNT} registros no hicieron la ida y vuelta "
        f"(el primero, el índice {chosen[0]}); paso: fraude"
    )


@pytest.mark.parametrize("mode", MODES)
def test_authorization_stage(monkeypatch: pytest.MonkeyPatch, plain, accounts, mode: str) -> None:
    _break(monkeypatch, mode, {"0210"}, {_stan(plain, 5)})
    with pytest.raises(BatchError) as info:
        authorize_batch(plain, accounts)
    assert info.value.stage == "autorización"
    assert str(info.value) == (
        f"1 de {COUNT} registros no hicieron la ida y vuelta "
        "(el primero, el índice 5); paso: autorización"
    )


@pytest.mark.parametrize("mode", MODES)
def test_reversals_stage(monkeypatch: pytest.MonkeyPatch, plain, mode: str) -> None:
    fine = generate_reversals(plain, SEED, 100)
    victim = fine[3]
    _break(monkeypatch, mode, {"0400"}, {victim.request.fields[11]})
    with pytest.raises(BatchError) as info:
        generate_reversals(plain, SEED, 100)
    assert info.value.stage == "reversos"
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, len(fine), 3)
    assert str(info.value).endswith("; paso: reversos")
    assert victim.original_index != 3  # posición entre los reversos, no índice en el lote


# ---------- fraude ----------


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("mti", ["0200", "0210"])
def test_fraud_one_message_fails_either_of_the_pair(
    monkeypatch: pytest.MonkeyPatch, plain, mode: str, mti: str
) -> None:
    chosen = _chosen(plain)
    _break(monkeypatch, mode, {mti}, {_stan(plain, chosen[2])})
    with pytest.raises(BatchError) as info:
        _fraud(plain)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, COUNT, chosen[2])


def test_fraud_both_messages_of_one_record_count_once(monkeypatch: pytest.MonkeyPatch, plain) -> None:
    chosen = _chosen(plain)
    _break(monkeypatch, "encode", {"0200", "0210"}, {_stan(plain, chosen[1])})
    with pytest.raises(BatchError) as info:
        _fraud(plain)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, COUNT, chosen[1])


def test_fraud_index_is_in_the_batch_not_among_the_frauds(
    monkeypatch: pytest.MonkeyPatch, plain
) -> None:
    chosen = _chosen(plain)
    position = 3
    assert chosen[position] != position
    _break(monkeypatch, "encode", {"0200"}, {_stan(plain, chosen[position])})
    with pytest.raises(BatchError) as info:
        _fraud(plain)
    assert info.value.first_index == chosen[position] != position
    assert info.value.total == COUNT != len(chosen)


def test_fraud_counts_records_and_reports_the_first_after_processing_all(
    monkeypatch: pytest.MonkeyPatch, plain
) -> None:
    chosen = _chosen(plain)
    failing = [chosen[1], chosen[4], chosen[-1]]
    stans = {_stan(plain, index) for index in failing}
    seen: list[tuple[str, str]] = []
    _break(monkeypatch, "encode", {"0200", "0210"}, stans, seen)
    with pytest.raises(BatchError) as info:
        _fraud(plain)
    assert (info.value.failed, info.value.total, info.value.first_index) == (3, COUNT, chosen[1])
    # se procesaron todos los elegidos, también los posteriores al primer fallo
    assert {stan for _, stan in seen} >= {_stan(plain, index) for index in chosen}


def test_fraud_failure_in_the_last_chosen_record_is_not_missed(
    monkeypatch: pytest.MonkeyPatch, plain
) -> None:
    chosen = _chosen(plain)
    _break(monkeypatch, "decode", {"0210"}, {_stan(plain, chosen[-1])})
    with pytest.raises(BatchError) as info:
        _fraud(plain)
    assert (info.value.failed, info.value.first_index) == (1, chosen[-1])


def test_fraud_does_not_touch_the_codec_for_unchosen_records(
    monkeypatch: pytest.MonkeyPatch, plain
) -> None:
    chosen = _chosen(plain)
    seen: list[tuple[str, str]] = []
    _break(monkeypatch, "none", set(), set(), seen)
    result = _fraud(plain)
    assert len(result) == COUNT
    assert len(seen) == 2 * len(chosen)
    assert {stan for _, stan in seen} == {_stan(plain, index) for index in chosen}


def test_fraud_each_message_is_checked_once_and_its_bytes_come_from_round_trip(
    monkeypatch: pytest.MonkeyPatch, plain
) -> None:
    chosen = _chosen(plain)
    calls: list[Message] = []
    from iso8583sim.usecases import fraud as fraud_module

    def spy(message: Message) -> tuple[bool, bytes]:
        calls.append(message)
        return round_trip(message)

    monkeypatch.setattr(fraud_module, "round_trip", spy)
    result = _fraud(plain)
    assert len(calls) == 2 * len(chosen)
    for index in chosen:
        assert result[index].request in calls and result[index].response in calls
        assert result[index].request_wire == round_trip(result[index].request)[1]


# ---------- autorizador ----------


@pytest.mark.parametrize("mode", MODES)
def test_authorization_one_message_fails(
    monkeypatch: pytest.MonkeyPatch, plain, accounts, mode: str
) -> None:
    _break(monkeypatch, mode, {"0210"}, {_stan(plain, 7)})
    with pytest.raises(BatchError) as info:
        authorize_batch(plain, accounts)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, COUNT, 7)


def test_authorization_counts_all_and_reports_the_first(
    monkeypatch: pytest.MonkeyPatch, plain, accounts
) -> None:
    failing = [9, 3, 250]
    seen: list[tuple[str, str]] = []
    _break(monkeypatch, "encode", {"0210"}, {_stan(plain, i) for i in failing}, seen)
    with pytest.raises(BatchError) as info:
        authorize_batch(plain, accounts)
    assert (info.value.failed, info.value.total, info.value.first_index) == (3, COUNT, 3)
    assert {stan for mti, stan in seen if mti == "0210"} == {_stan(plain, i) for i in range(COUNT)}


def test_authorization_does_not_check_the_incoming_0200(
    monkeypatch: pytest.MonkeyPatch, plain, accounts
) -> None:
    _break(monkeypatch, "encode", {"0200"}, {_stan(plain, 2)})
    assert len(authorize_batch(plain, accounts)) == COUNT


def test_authorization_response_wire_comes_from_round_trip(plain, accounts) -> None:
    result = authorize_batch(plain, accounts)
    for record in result:
        assert record.response_wire == round_trip(record.response)[1]
        assert record.response_wire != b""


def test_authorizer_errors_still_come_out_unchanged(plain, accounts) -> None:
    from iso8583sim.domain.authorizer import InvalidRequestError

    broken = list(plain)
    request = broken[4].request
    fields = {k: v for k, v in request.fields.items() if k != 2}
    broken[4] = BatchRecord(
        broken[4].transaction,
        Message(request.mti, fields),
        broken[4].response,
        broken[4].request_wire,
        broken[4].response_wire,
    )
    with pytest.raises(InvalidRequestError):
        authorize_batch(tuple(broken), accounts)


# ---------- ninguna falla en lo normal ----------


def test_nothing_fails_with_the_real_codec(plain, accounts) -> None:
    fraud = _fraud(plain)
    authorized: Callable = _auth(accounts)
    assert len(authorized(fraud)) == COUNT
    assert len(generate_reversals(authorized(fraud), SEED, 100)) > 0
