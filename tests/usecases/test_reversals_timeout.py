"""generate_reversals con timeout: causas, cantidades, candidatas, retardos, STAN, validacion y errores."""

import dataclasses
import random
from collections import Counter
from datetime import datetime

import pytest

from iso8583sim.usecases import reversals
from iso8583sim.domain.batch import BatchRecord, transaction_to_messages
from iso8583sim.usecases.batch import BatchError, generate_batch
from iso8583sim.domain.reversals import ReversalRecord
from iso8583sim.usecases.reversals import generate_reversals
from iso8583sim.features.codec import CodecError, Message, decode, encode
from iso8583sim.features.generation import ACCEPTORS, InvalidParameterError, Transaction
from iso8583sim.features.generation import build_card_pool

_CARD = dataclasses.replace(build_card_pool(1, 10)[0], pan="9990000000000001")
_ACCEPTOR = dataclasses.replace(
    ACCEPTORS[0],
    merchant_id="MERCHANT0000042",
    terminal_id="TERM0077",
    acquirer_id="40000000009",
    mcc="5733",
)
_TS = datetime(2026, 3, 4, 5, 6, 7)


def _tx(**changes: object) -> Transaction:
    base = Transaction(
        timestamp=_TS,
        card=_CARD,
        acceptor=_ACCEPTOR,
        amount=12345,
        currency="484",
        processing_code="010000",
        pos_entry_mode="071",
        pos_condition_code="59",
        stan="000123",
        rrn="606005000123",
        response_code="00",
        auth_code="A1B2C3",
    )
    return dataclasses.replace(base, **changes)


def _record(**changes: object) -> BatchRecord:
    tx = _tx(**changes)
    request, response = transaction_to_messages(tx)
    return BatchRecord(tx, request, response, encode(request), encode(response))


def _declined(**changes: object) -> BatchRecord:
    return _record(response_code="05", auth_code=None, **changes)


def _approved_batch(count: int) -> tuple[BatchRecord, ...]:
    return tuple(_record(rrn=f"{index:012d}") for index in range(count))


def _declined_batch(count: int) -> tuple[BatchRecord, ...]:
    return tuple(_declined(rrn=f"{index:012d}") for index in range(count))


def _mixed_batch() -> tuple[BatchRecord, ...]:
    """Doce registros: aprobados en las posiciones pares, declinados en las impares."""
    return tuple(
        _record(rrn=f"{index:012d}") if index % 2 == 0 else _declined(rrn=f"{index:012d}")
        for index in range(12)
    )


def _causes(revs: tuple[ReversalRecord, ...]) -> Counter[str]:
    return Counter(rev.cause for rev in revs)


def _indexes(revs: tuple[ReversalRecord, ...]) -> list[int]:
    return [rev.original_index for rev in revs]


# --- campos y forma del reverso por timeout (esperados escritos a mano) --------------------

TIMEOUT_REQUEST_FIELDS = {
    2: "9990000000000001",
    3: "010000",
    4: "000000012345",
    7: "0304050637",  # 05:06:07 + 30 s = 05:06:37
    11: "000002",  # n = 1, p = 0
    12: "050637",
    13: "0304",
    32: "40000000009",
    37: "606005000123",
    41: "TERM0077",
    42: "MERCHANT0000042",
    49: "484",
    90: "0200" + "000123" + "0304050607" + "40000000009" + "00000000000",
}


def test_timeout_request_fields_are_exact_for_an_approved_original() -> None:
    (rev,) = generate_reversals((_record(),), 1, 0, 1000)
    assert rev.request == Message("0400", TIMEOUT_REQUEST_FIELDS)


def test_timeout_response_fields_are_exact_for_an_approved_original() -> None:
    (rev,) = generate_reversals((_record(),), 1, 0, 1000)
    assert rev.response == Message("0410", {**TIMEOUT_REQUEST_FIELDS, 39: "00"})


def test_timeout_on_a_declined_original_has_de39_00_and_the_same_fields() -> None:
    (rev,) = generate_reversals((_declined(),), 1, 0, 1000)
    assert rev.cause == "timeout"
    assert rev.request == Message("0400", TIMEOUT_REQUEST_FIELDS)
    assert rev.response == Message("0410", {**TIMEOUT_REQUEST_FIELDS, 39: "00"})
    assert rev.response.fields[39] == "00"


def test_timeout_message_has_no_de38_no_pos_data_and_ascending_fields() -> None:
    (rev,) = generate_reversals((_record(),), 1, 0, 1000)
    for number in (18, 22, 25, 38):
        assert number not in rev.request.fields
        assert number not in rev.response.fields
    assert 39 not in rev.request.fields
    assert list(rev.request.fields) == sorted(rev.request.fields)
    assert list(rev.response.fields) == sorted(rev.response.fields)


def test_timeout_record_values_and_wires() -> None:
    (rev,) = generate_reversals((_record(),), 1, 0, 1000)
    assert type(rev) is ReversalRecord
    assert rev.original_index == 0
    assert rev.cause == "timeout"
    assert rev.timestamp == datetime(2026, 3, 4, 5, 6, 37)
    assert rev.request_wire == encode(rev.request)
    assert rev.response_wire == encode(rev.response)
    assert decode(rev.request_wire) == rev.request
    assert decode(rev.response_wire) == rev.response


def test_timeout_de90_pads_short_de32_and_takes_the_request_values() -> None:
    record = _declined(acceptor=dataclasses.replace(_ACCEPTOR, acquirer_id="123456"))
    fields = {**record.request.fields, 11: "000777", 7: "0909090909"}
    other = dataclasses.replace(record, request=Message("0100", fields))
    (rev,) = generate_reversals((other,), 1, 0, 1000)
    assert rev.request.fields[90] == "0100" + "000777" + "0909090909" + "00000123456" + "0" * 11
    assert len(rev.request.fields[90]) == 42


def test_timeout_values_come_from_request_fields_not_from_the_bytes() -> None:
    record = _declined()
    other = dataclasses.replace(
        record,
        request=Message(
            record.request.mti,
            {**record.request.fields, 2: "9990000000000009", 4: "000000000777", 49: "840"},
        ),
        request_wire=b"",
        response_wire=b"",
    )
    (rev,) = generate_reversals((other,), 1, 0, 1000)
    assert rev.request.fields[2] == "9990000000000009"
    assert rev.request.fields[4] == "000000000777"
    assert rev.request.fields[49] == "840"


# --- retardos por causa y cruces de fecha --------------------------------------------------


def test_void_keeps_sixty_seconds_and_timeout_uses_thirty() -> None:
    record = _record(timestamp=datetime(2026, 3, 4, 5, 6, 7))
    (void,) = generate_reversals((record,), 1, 1000, 0)
    (timeout,) = generate_reversals((record,), 1, 0, 1000)
    assert void.timestamp == datetime(2026, 3, 4, 5, 7, 7)
    assert timeout.timestamp == datetime(2026, 3, 4, 5, 6, 37)


@pytest.mark.parametrize(
    ("start", "de7", "de12", "de13", "moment"),
    [
        (datetime(2026, 3, 4, 5, 6, 7), "0304050637", "050637", "0304", datetime(2026, 3, 4, 5, 6, 37)),
        (datetime(2026, 3, 4, 23, 59, 20), "0304235950", "235950", "0304", datetime(2026, 3, 4, 23, 59, 50)),
        (datetime(2026, 3, 4, 23, 59, 40), "0305000010", "000010", "0305", datetime(2026, 3, 5, 0, 0, 10)),
        (datetime(2026, 12, 31, 23, 59, 40), "0101000010", "000010", "0101", datetime(2027, 1, 1, 0, 0, 10)),
        (datetime(2028, 2, 28, 23, 59, 59), "0229000029", "000029", "0229", datetime(2028, 2, 29, 0, 0, 29)),
        (datetime(2026, 2, 28, 23, 59, 59), "0301000029", "000029", "0301", datetime(2026, 3, 1, 0, 0, 29)),
        (datetime(2026, 3, 4, 5, 6, 30), "0304050700", "050700", "0304", datetime(2026, 3, 4, 5, 7, 0)),
    ],
)
def test_timeout_moment_is_thirty_seconds_after_the_original(
    start: datetime, de7: str, de12: str, de13: str, moment: datetime
) -> None:
    (rev,) = generate_reversals((_record(timestamp=start),), 1, 0, 1000)
    assert rev.timestamp == moment
    for message in (rev.request, rev.response):
        assert message.fields[7] == de7
        assert message.fields[12] == de12
        assert message.fields[13] == de13


def test_same_instant_crosses_midnight_for_void_but_not_for_timeout() -> None:
    record = _record(timestamp=datetime(2026, 3, 4, 23, 59, 20))
    (void,) = generate_reversals((record,), 1, 1000, 0)
    (timeout,) = generate_reversals((record,), 1, 0, 1000)
    assert void.request.fields[13] == "0305"
    assert timeout.request.fields[13] == "0304"


# --- cantidades exactas --------------------------------------------------------------------


def test_zero_timeout_per_mille_gives_only_voids() -> None:
    revs = generate_reversals(_approved_batch(10), 1, 500, 0)
    assert _causes(revs) == {"void": 5}


def test_zero_for_both_gives_empty_tuple() -> None:
    assert generate_reversals(_approved_batch(5), 1, 0, 0) == ()
    assert generate_reversals(_mixed_batch(), 1, 0) == ()


def test_default_timeout_per_mille_is_zero() -> None:
    records = _mixed_batch()
    assert generate_reversals(records, 3, 500) == generate_reversals(records, 3, 500, 0)
    assert _causes(generate_reversals(records, 3, 500)) == {"void": 3}


def test_full_timeout_on_approved_batch_gives_only_timeouts() -> None:
    revs = generate_reversals(_approved_batch(7), 2, 0, 1000)
    assert _indexes(revs) == list(range(7))
    assert _causes(revs) == {"timeout": 7}


def test_timeout_hits_declined_originals_too() -> None:
    revs = generate_reversals(_declined_batch(6), 2, 0, 1000)
    assert _indexes(revs) == list(range(6))
    assert _causes(revs) == {"timeout": 6}


def test_void_never_hits_a_declined_original_even_with_timeout_active() -> None:
    records = _mixed_batch()
    revs = generate_reversals(records, 4, 1000, 0)
    assert _indexes(revs) == [0, 2, 4, 6, 8, 10]
    assert _causes(revs) == {"void": 6}


def test_void_and_timeout_full_reverse_every_record_once_with_void_on_approved() -> None:
    records = _mixed_batch()
    revs = generate_reversals(records, 4, 1000, 1000)
    assert _indexes(revs) == list(range(12))
    for rev in revs:
        assert rev.cause == ("void" if rev.original_index % 2 == 0 else "timeout")


@pytest.mark.parametrize(
    ("size", "per_mille", "timeout_per_mille", "voids", "timeouts"),
    [
        (10, 500, 500, 5, 2),  # candidatas 5 -> 2 (no 5 sobre el total ni sobre las aprobadas)
        (10, 500, 1000, 5, 5),
        (10, 1000, 1000, 10, 0),  # sin candidatas
        (10, 999, 1000, 9, 1),
        (10, 0, 500, 0, 5),
        (3, 0, 333, 0, 0),
        (3, 0, 334, 0, 1),
        (3, 0, 666, 0, 1),
        (3, 0, 667, 0, 2),
        (7, 0, 999, 0, 6),
        (1, 0, 999, 0, 0),
        (1, 0, 1000, 0, 1),
        (10, 100, 100, 1, 0),  # candidatas 9 * 100 // 1000 = 0
        (10, 100, 112, 1, 1),  # 9 * 112 // 1000 = 1
        (10, 100, 111, 1, 0),  # 9 * 111 // 1000 = 0
    ],
)
def test_counts_on_an_approved_batch(
    size: int, per_mille: int, timeout_per_mille: int, voids: int, timeouts: int
) -> None:
    revs = generate_reversals(_approved_batch(size), 5, per_mille, timeout_per_mille)
    assert _causes(revs) == Counter({"void": voids, "timeout": timeouts} if voids + timeouts else {})
    assert len(revs) == voids + timeouts


@pytest.mark.parametrize(
    ("per_mille", "timeout_per_mille", "voids", "timeouts"),
    [
        (500, 500, 3, 4),  # 6 aprobadas -> 3; candidatas 9 -> 4 (sobre el total serian 6)
        (500, 0, 3, 0),
        (0, 500, 0, 6),  # candidatas 12 -> 6
        (0, 1000, 0, 12),
        (1000, 500, 6, 3),  # candidatas 6 -> 3
        (1000, 1000, 6, 6),
        (333, 100, 1, 1),  # 6*333//1000 = 1; candidatas 11 * 100 // 1000 = 1
    ],
)
def test_counts_on_a_mixed_batch(
    per_mille: int, timeout_per_mille: int, voids: int, timeouts: int
) -> None:
    revs = generate_reversals(_mixed_batch(), 6, per_mille, timeout_per_mille)
    assert _causes(revs) == Counter({"void": voids, "timeout": timeouts} if voids + timeouts else {})
    assert len(revs) == voids + timeouts


def test_nobody_is_reversed_twice_and_output_is_ascending() -> None:
    records = _mixed_batch()
    for seed in range(20):
        revs = generate_reversals(records, seed, 500, 700)
        indexes = _indexes(revs)
        assert len(indexes) == 3 + 6  # 3 cancelaciones + 9 * 700 // 1000 = 6
        assert len(set(indexes)) == len(indexes)
        assert indexes == sorted(indexes)


def test_voids_only_come_from_approved_and_timeouts_from_anyone() -> None:
    records = _mixed_batch()
    seen_declined_timeout = False
    seen_approved_timeout = False
    for seed in range(30):
        for rev in generate_reversals(records, seed, 500, 500):
            approved = records[rev.original_index].transaction.response_code == "00"
            if rev.cause == "void":
                assert approved
            elif approved:
                seen_approved_timeout = True
            else:
                seen_declined_timeout = True
    assert seen_approved_timeout
    assert seen_declined_timeout


def test_timeouts_ignore_the_response_code_of_the_transaction_and_the_0210() -> None:
    record = _record()
    other = dataclasses.replace(
        record, response=Message("0210", {**record.response.fields, 39: "05"})
    )
    (rev,) = generate_reversals((other,), 1, 0, 1000)
    assert rev.cause == "timeout"
    declined = _declined()
    declined = dataclasses.replace(
        declined, response=Message("0210", {**declined.response.fields, 39: "00"})
    )
    assert generate_reversals((declined,), 1, 1000, 0) == ()


def test_batch_without_approved_only_has_timeouts() -> None:
    revs = generate_reversals(_declined_batch(4), 1, 1000, 500)
    assert _causes(revs) == {"timeout": 2}


def test_works_on_a_real_batch() -> None:
    batch = generate_batch(3, 200, datetime(2026, 3, 2))
    approved = sum(1 for r in batch if r.transaction.response_code == "00")
    revs = generate_reversals(batch, 3, 250, 100)
    voids = approved * 250 // 1000
    timeouts = (len(batch) - voids) * 100 // 1000
    assert _causes(revs) == Counter({"void": voids, "timeout": timeouts})
    for rev in revs:
        original = batch[rev.original_index]
        if rev.cause == "void":
            assert original.transaction.response_code == "00"
        assert decode(rev.request_wire) == rev.request
        assert decode(rev.response_wire) == rev.response


# --- orden, STAN por posicion global y retardo por causa en una salida mezclada -------------


def test_mixed_output_is_ordered_by_original_index_with_per_cause_delay_and_global_stan() -> None:
    records = tuple(
        _record(rrn=f"{index:012d}", timestamp=datetime(2026, 3, 4, 5, index, 0))
        if index % 2 == 0
        else _declined(rrn=f"{index:012d}", timestamp=datetime(2026, 3, 4, 5, index, 0))
        for index in range(8)
    )
    revs = generate_reversals(records, 9, 1000, 1000)  # pares: void; impares: timeout
    assert _indexes(revs) == list(range(8))
    for position, rev in enumerate(revs):
        original = records[rev.original_index]
        delay = 60 if rev.original_index % 2 == 0 else 30
        expected = original.transaction.timestamp.replace(
            minute=original.transaction.timestamp.minute + delay // 60,
            second=delay % 60,
        )
        assert rev.timestamp == expected
        assert rev.request.fields[11] == f"{8 + position + 1:06d}"
        assert rev.response.fields[11] == f"{8 + position + 1:06d}"
        assert rev.request.fields[37] == original.request.fields[37]
        assert rev.request.fields[90][4:10] == original.request.fields[11]


def test_stan_counts_the_position_over_both_causes() -> None:
    records = _mixed_batch()  # n = 12
    revs = generate_reversals(records, 1, 500, 500)  # 3 + 4 = 7 reversos
    assert [rev.request.fields[11] for rev in revs] == [f"{13 + p:06d}" for p in range(7)]
    assert revs[-1].original_index > 6


def test_stan_wraps_around_with_timeouts() -> None:
    big = (_declined(),) * 999_999
    revs = generate_reversals(big, 1, 0, 1)  # 999 timeouts
    assert [revs[0].request.fields[11], revs[1].request.fields[11], revs[-1].request.fields[11]] == [
        "000001",
        "000002",
        "000999",
    ]


# --- determinismo --------------------------------------------------------------------------


def test_same_arguments_same_result_with_both_causes() -> None:
    records = _mixed_batch()
    assert generate_reversals(records, 9, 400, 400) == generate_reversals(records, 9, 400, 400)


def test_seed_changes_the_timeout_selection_with_the_voids_fixed() -> None:
    records = _approved_batch(30)
    selections = {
        tuple(_indexes(generate_reversals(records, seed, 0, 300))) for seed in range(8)
    }
    assert len(selections) > 1


def test_seed_changes_the_whole_selection_with_both_causes() -> None:
    records = _mixed_batch()
    selections = {
        tuple((rev.original_index, rev.cause) for rev in generate_reversals(records, seed, 500, 500))
        for seed in range(12)
    }
    assert len(selections) > 1


def test_global_random_state_is_irrelevant_and_not_consumed() -> None:
    records = _mixed_batch()
    random.seed(1)
    first = generate_reversals(records, 9, 400, 400)
    random.seed(2)
    random.random()
    assert generate_reversals(records, 9, 400, 400) == first
    random.seed(5)
    expected = random.random()
    random.seed(5)
    generate_reversals(records, 9, 400, 400)
    assert random.random() == expected


def test_arguments_are_not_modified() -> None:
    records = _mixed_batch()
    snapshot = [
        (dict(r.request.fields), dict(r.response.fields), r.request_wire, r.transaction)
        for r in records
    ]
    generate_reversals(records, 1, 500, 500)
    assert [
        (dict(r.request.fields), dict(r.response.fields), r.request_wire, r.transaction)
        for r in records
    ] == snapshot
    assert len(records) == 12


# --- validacion (una sola tabla ordenada) --------------------------------------------------


def _assert_invalid(parameter: str, *args: object) -> None:
    with pytest.raises(InvalidParameterError) as info:
        generate_reversals(*args)  # type: ignore[arg-type]
    assert info.value.parameter == parameter


@pytest.mark.parametrize("value", [-1, 1001, True, False, 0.5, 500.0, "500", None])
def test_invalid_timeout_per_mille(value: object) -> None:
    _assert_invalid("timeout_per_mille", (_record(),), 1, 500, value)


@pytest.mark.parametrize("value", [0, 1, 999, 1000])
def test_timeout_per_mille_bounds_are_valid(value: int) -> None:
    generate_reversals((_record(),), 1, 500, value)


def test_per_mille_wins_over_timeout_per_mille() -> None:
    _assert_invalid("per_mille", (_record(),), 1, 1001, 1001)


def test_seed_wins_over_timeout_per_mille() -> None:
    _assert_invalid("seed", (_record(),), True, 500, 1001)


def test_records_wins_over_timeout_per_mille() -> None:
    _assert_invalid("records", (), 1, 500, 1001)


def test_timeout_per_mille_is_validated_before_any_codec_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(message: Message) -> bytes:
        raise AssertionError("no debe codificar")

    monkeypatch.setattr(reversals, "encode", boom)
    _assert_invalid("timeout_per_mille", (_record(),), 1, 500, 1001)


def test_timeout_per_mille_can_be_given_by_keyword() -> None:
    (rev,) = generate_reversals(_declined_batch(1), 1, per_mille=0, timeout_per_mille=1000)
    assert rev.cause == "timeout"


# --- BatchError: posicion en la salida, no indice de la original ---------------------------


def _fail_encode_for_stans(monkeypatch: pytest.MonkeyPatch, stans: set[str]) -> None:
    real_encode = reversals.encode

    def fake(message: Message) -> bytes:
        if message.fields[11] in stans:
            raise CodecError("falla simulada")
        return real_encode(message)

    monkeypatch.setattr(reversals, "encode", fake)


def test_first_index_is_the_output_position_not_the_original_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # tres declinadas seguidas de tres aprobadas: los reversos son las originales 3, 4, 5
    records = _declined_batch(3) + tuple(_record(rrn=f"{i:012d}") for i in range(3, 6))
    revs = generate_reversals(records, 1, 1000, 0)
    assert _indexes(revs) == [3, 4, 5]
    _fail_encode_for_stans(monkeypatch, {"000008"})  # n = 6; posicion 1 -> original 4
    with pytest.raises(BatchError) as info:
        generate_reversals(records, 1, 1000, 0)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 3, 1)


def test_first_index_is_zero_when_the_first_reversal_fails_with_a_later_original(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = _declined_batch(4) + (_record(rrn="000000000009"),)
    _fail_encode_for_stans(monkeypatch, {"000006"})  # n = 5; posicion 0 -> original 4
    with pytest.raises(BatchError) as info:
        generate_reversals(records, 1, 1000, 0)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 1, 0)


def test_batch_error_with_timeouts_counts_total_over_both_causes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = _mixed_batch()  # n = 12; todos reversados: pares void, impares timeout
    _fail_encode_for_stans(monkeypatch, {"000016", "000020"})  # posiciones 3 (timeout) y 7
    with pytest.raises(BatchError) as info:
        generate_reversals(records, 1, 1000, 1000)
    assert (info.value.failed, info.value.total, info.value.first_index) == (2, 12, 3)


def test_batch_error_on_a_timeout_only_run(monkeypatch: pytest.MonkeyPatch) -> None:
    records = _declined_batch(5)
    _fail_encode_for_stans(monkeypatch, {"000008"})  # n = 5; posicion 2
    with pytest.raises(BatchError) as info:
        generate_reversals(records, 1, 0, 1000)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 5, 2)


def test_all_reversals_are_processed_before_batch_error(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    real_encode = reversals.encode

    def fake(message: Message) -> bytes:
        if message.mti == "0400":
            seen.append(message.fields[11])
        if message.fields[11] == "000007":
            raise CodecError("falla simulada")
        return real_encode(message)

    monkeypatch.setattr(reversals, "encode", fake)
    with pytest.raises(BatchError):
        generate_reversals(_declined_batch(5), 1, 0, 1000)
    assert seen == ["000006", "000007", "000008", "000009", "000010"]


def test_timeout_round_trip_mismatch_counts_as_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    real_decode = reversals.decode

    def fake(data: bytes) -> Message:
        message = real_decode(data)
        if message.mti == "0410" and message.fields[11] == "000007":
            return Message(message.mti, {})
        return message

    monkeypatch.setattr(reversals, "decode", fake)
    with pytest.raises(BatchError) as info:
        generate_reversals(_declined_batch(5), 1, 0, 1000)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 5, 1)


def test_timeout_codec_error_in_decode_raises_batch_error(monkeypatch: pytest.MonkeyPatch) -> None:
    real_decode = reversals.decode

    def fake(data: bytes) -> Message:
        message = real_decode(data)
        if message.mti == "0400" and message.fields[11] == "000008":
            raise CodecError("falla simulada")
        return message

    monkeypatch.setattr(reversals, "decode", fake)
    with pytest.raises(BatchError) as info:
        generate_reversals(_declined_batch(5), 1, 0, 1000)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 5, 2)


def test_other_exceptions_propagate_with_timeouts(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(message: Message) -> bytes:
        raise RuntimeError("otra")

    monkeypatch.setattr(reversals, "encode", boom)
    with pytest.raises(RuntimeError):
        generate_reversals(_declined_batch(2), 1, 0, 1000)


# --- KeyError: solo en elegidos y gana siempre ---------------------------------------------


def _without(record: BatchRecord, number: int) -> BatchRecord:
    fields = {k: v for k, v in record.request.fields.items() if k != number}
    return dataclasses.replace(record, request=Message("0200", fields))


@pytest.mark.parametrize("missing", [2, 3, 4, 7, 11, 32, 37, 41, 42, 49])
def test_missing_de_in_a_timeout_original_propagates_key_error(missing: int) -> None:
    with pytest.raises(KeyError):
        generate_reversals((_without(_declined(), missing),), 1, 0, 1000)


def test_missing_de_in_a_record_that_is_not_chosen_does_not_matter() -> None:
    broken = _without(_declined(), 2)
    revs = generate_reversals((broken, _record()), 1, 1000, 0)
    assert _indexes(revs) == [1]
    # con timeout activo pero cantidad 0 (1 candidata * 500 // 1000) tampoco se lee
    revs = generate_reversals((broken,), 1, 0, 500)
    assert revs == ()


def test_missing_de_in_an_approved_record_not_chosen_as_void_or_timeout_does_not_matter() -> None:
    broken = _without(_record(), 4)
    assert generate_reversals((broken, _declined()), 1, 0, 0) == ()
    # 2 candidatas * 500 // 1000 = 1: solo se lee el elegido; el otro puede estar roto
    for seed in range(10):
        try:
            (rev,) = generate_reversals((broken, _declined()), seed, 0, 500)
        except KeyError:
            continue
        assert rev.original_index == 1
        break
    else:
        pytest.fail("la original rota se eligio siempre")


def test_key_error_wins_over_an_earlier_batch_error(monkeypatch: pytest.MonkeyPatch) -> None:
    records = (_declined(rrn="000000000001"), _without(_declined(rrn="000000000002"), 32))
    _fail_encode_for_stans(monkeypatch, {"000003"})  # n = 2; posicion 0 falla
    with pytest.raises(KeyError):
        generate_reversals(records, 1, 0, 1000)


def test_key_error_wins_over_a_later_batch_error(monkeypatch: pytest.MonkeyPatch) -> None:
    records = (_without(_declined(rrn="000000000001"), 32), _declined(rrn="000000000002"))
    _fail_encode_for_stans(monkeypatch, {"000004"})  # n = 2; posicion 1 falla
    with pytest.raises(KeyError):
        generate_reversals(records, 1, 0, 1000)


def test_key_error_is_raised_as_soon_as_it_appears(monkeypatch: pytest.MonkeyPatch) -> None:
    records = (_without(_declined(rrn="000000000001"), 41), _declined(rrn="000000000002"))
    calls: list[str] = []
    real_encode = reversals.encode

    def spy(message: Message) -> bytes:
        calls.append(message.mti)
        return real_encode(message)

    monkeypatch.setattr(reversals, "encode", spy)
    with pytest.raises(KeyError):
        generate_reversals(records, 1, 0, 1000)
    assert calls == []


def test_key_error_in_a_void_original_still_propagates_with_timeouts_on() -> None:
    records = (_without(_record(rrn="000000000001"), 49),)
    with pytest.raises(KeyError):
        generate_reversals(records, 1, 1000, 1000)
