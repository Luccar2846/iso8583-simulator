"""generate_reversals: elegibilidad, cantidad, campos, DE 90, validacion y errores del colaborador."""

import dataclasses
import random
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


def _approved_batch(count: int) -> tuple[BatchRecord, ...]:
    return tuple(_record(rrn=f"{index:012d}") for index in range(count))


def _mixed_batch() -> tuple[BatchRecord, ...]:
    """Doce registros: aprobados en las posiciones pares, declinados en las impares."""
    return tuple(
        _record(
            rrn=f"{index:012d}",
            response_code="00" if index % 2 == 0 else "05",
            auth_code="A1B2C3" if index % 2 == 0 else None,
        )
        for index in range(12)
    )


# --- campos del reverso (esperados escritos a mano) ----------------------------------------

EXPECTED_REQUEST_FIELDS = {
    2: "9990000000000001",
    3: "010000",
    4: "000000012345",
    7: "0304050607",
    11: "000002",
    12: "050707",
    13: "0304",
    32: "40000000009",
    37: "606005000123",
    41: "TERM0077",
    42: "MERCHANT0000042",
    49: "484",
    90: "0200" + "000123" + "0304050607" + "40000000009" + "00000000000",
}


def test_reversal_request_fields_are_exact() -> None:
    # momento = 05:06:07 + 60 s = 05:07:07; n = 1, p = 0 -> STAN 000002
    (rev,) = generate_reversals((_record(),), 1, 1000)
    assert rev.request == Message("0400", {**EXPECTED_REQUEST_FIELDS, 7: "0304050707"})


def test_reversal_response_fields_are_exact() -> None:
    (rev,) = generate_reversals((_record(),), 1, 1000)
    expected = {**EXPECTED_REQUEST_FIELDS, 7: "0304050707", 39: "00"}
    assert rev.response == Message("0410", expected)


def test_reversal_fields_are_in_ascending_order() -> None:
    (rev,) = generate_reversals((_record(),), 1, 1000)
    assert list(rev.request.fields) == sorted(rev.request.fields)
    assert list(rev.response.fields) == sorted(rev.response.fields)


def test_reversal_has_no_pos_data_nor_auth_code() -> None:
    (rev,) = generate_reversals((_record(),), 1, 1000)
    for number in (18, 22, 25, 38):
        assert number not in rev.request.fields
        assert number not in rev.response.fields
    assert 39 not in rev.request.fields


def test_reversal_record_values() -> None:
    (rev,) = generate_reversals((_record(),), 1, 1000)
    assert type(rev) is ReversalRecord
    assert rev.original_index == 0
    assert rev.cause == "void"
    assert rev.timestamp == datetime(2026, 3, 4, 5, 7, 7)


def test_reversal_wires_are_the_encoded_messages_and_round_trip() -> None:
    (rev,) = generate_reversals((_record(),), 1, 1000)
    assert rev.request_wire == encode(rev.request)
    assert rev.response_wire == encode(rev.response)
    assert decode(rev.request_wire) == rev.request
    assert decode(rev.response_wire) == rev.response


def test_reversal_record_is_frozen() -> None:
    (rev,) = generate_reversals((_record(),), 1, 1000)
    with pytest.raises(dataclasses.FrozenInstanceError):
        rev.cause = "timeout"  # type: ignore[misc]


def test_reversal_record_field_order() -> None:
    names = [field.name for field in dataclasses.fields(ReversalRecord)]
    assert names == [
        "original_index",
        "timestamp",
        "cause",
        "request",
        "response",
        "request_wire",
        "response_wire",
    ]


def test_result_is_a_tuple() -> None:
    assert type(generate_reversals(_approved_batch(3), 1, 1000)) is tuple


def test_values_come_from_request_fields_not_from_the_transaction_or_the_bytes() -> None:
    record = _record()
    other = dataclasses.replace(
        record,
        request=Message(
            record.request.mti,
            {**record.request.fields, 2: "9990000000000009", 4: "000000000777", 49: "840"},
        ),
        request_wire=b"",
        response_wire=b"",
    )
    (rev,) = generate_reversals((other,), 1, 1000)
    assert rev.request.fields[2] == "9990000000000009"
    assert rev.request.fields[4] == "000000000777"
    assert rev.request.fields[49] == "840"


# --- DE 90 y vinculo -----------------------------------------------------------------------


def test_de90_pads_short_de32_with_zeros_to_eleven() -> None:
    record = _record(acceptor=dataclasses.replace(_ACCEPTOR, acquirer_id="123456"))
    (rev,) = generate_reversals((record,), 1, 1000)
    assert rev.request.fields[32] == "123456"
    assert rev.request.fields[90] == "0200" + "000123" + "0304050607" + "00000123456" + "0" * 11


def test_de90_has_42_digits() -> None:
    (rev,) = generate_reversals((_record(),), 1, 1000)
    assert len(rev.request.fields[90]) == 42
    assert rev.request.fields[90].isdigit()


def test_de90_takes_the_mti_of_the_original_request() -> None:
    record = _record()
    other = dataclasses.replace(record, request=Message("0100", record.request.fields))
    (rev,) = generate_reversals((other,), 1, 1000)
    assert rev.request.fields[90].startswith("0100")


def test_de90_uses_original_stan_and_original_transmission_time() -> None:
    # DE 11 y DE 7 de la original, no los del reverso (STAN 000002, hora +60 s)
    (rev,) = generate_reversals((_record(),), 1, 1000)
    assert rev.request.fields[90][4:10] == "000123"
    assert rev.request.fields[90][10:20] == "0304050607"
    assert rev.request.fields[11] != "000123"
    assert rev.request.fields[7] != "0304050607"


def test_de90_follows_the_request_fields_not_the_transaction() -> None:
    record = _record()
    fields = {**record.request.fields, 11: "000777", 7: "0909090909", 32: "55555555555"}
    other = dataclasses.replace(record, request=Message("0200", fields))
    (rev,) = generate_reversals((other,), 1, 1000)
    assert rev.request.fields[90] == "0200" + "000777" + "0909090909" + "55555555555" + "0" * 11


def test_reversal_rrn_equals_the_original() -> None:
    records = _approved_batch(5)
    for rev in generate_reversals(records, 3, 1000):
        original = records[rev.original_index]
        assert rev.request.fields[37] == original.request.fields[37]
        assert rev.response.fields[37] == original.request.fields[37]


# --- retardo y fechas ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("start", "de7", "de12", "de13", "moment"),
    [
        (datetime(2026, 3, 4, 5, 6, 7), "0304050707", "050707", "0304", datetime(2026, 3, 4, 5, 7, 7)),
        (datetime(2026, 3, 4, 23, 59, 30), "0305000030", "000030", "0305", datetime(2026, 3, 5, 0, 0, 30)),
        (datetime(2026, 12, 31, 23, 59, 30), "0101000030", "000030", "0101", datetime(2027, 1, 1, 0, 0, 30)),
        (datetime(2028, 2, 28, 23, 59, 59), "0229000059", "000059", "0229", datetime(2028, 2, 29, 0, 0, 59)),
        (datetime(2026, 2, 28, 23, 59, 59), "0301000059", "000059", "0301", datetime(2026, 3, 1, 0, 0, 59)),
        (datetime(2026, 3, 4, 5, 6, 0), "0304050700", "050700", "0304", datetime(2026, 3, 4, 5, 7, 0)),
    ],
)
def test_moment_is_sixty_seconds_after_the_original(
    start: datetime, de7: str, de12: str, de13: str, moment: datetime
) -> None:
    (rev,) = generate_reversals((_record(timestamp=start),), 1, 1000)
    assert rev.timestamp == moment
    for message in (rev.request, rev.response):
        assert message.fields[7] == de7
        assert message.fields[12] == de12
        assert message.fields[13] == de13


# --- STAN ----------------------------------------------------------------------------------


def test_stan_is_n_plus_position_plus_one() -> None:
    revs = generate_reversals(_approved_batch(5), 1, 1000)
    assert [rev.request.fields[11] for rev in revs] == ["000006", "000007", "000008", "000009", "000010"]
    assert [rev.response.fields[11] for rev in revs] == ["000006", "000007", "000008", "000009", "000010"]


def test_stan_uses_the_batch_size_not_the_number_of_approved() -> None:
    revs = generate_reversals(_mixed_batch(), 1, 1000)  # n = 12, 6 aprobadas
    assert [rev.request.fields[11] for rev in revs] == [f"{13 + p:06d}" for p in range(6)]


def test_stan_uses_the_position_in_the_output_not_the_original_index() -> None:
    records = _mixed_batch()
    revs = generate_reversals(records, 1, 500)  # 3 de 6 aprobadas
    assert [rev.request.fields[11] for rev in revs] == ["000013", "000014", "000015"]
    assert revs[-1].original_index > 2


def test_stan_wraps_around_at_999999() -> None:
    record = _record()
    big = (record,) * 999_999
    revs = generate_reversals(big, 1, 1)  # 999 reversos; (999999 + p) % 999999 + 1 = p + 1
    assert revs[0].request.fields[11] == "000001"
    assert revs[1].request.fields[11] == "000002"
    assert revs[-1].request.fields[11] == "000999"


# --- elegibilidad y cantidad ---------------------------------------------------------------


def test_only_approved_transactions_are_reversed() -> None:
    records = _mixed_batch()
    revs = generate_reversals(records, 7, 1000)
    assert [rev.original_index for rev in revs] == [0, 2, 4, 6, 8, 10]


def test_eligibility_is_decided_by_the_transaction_response_code() -> None:
    approved_tx = _record()
    # la transaccion es aprobada pero el 0210 dice otra cosa
    approved_tx = dataclasses.replace(
        approved_tx, response=Message("0210", {**approved_tx.response.fields, 39: "05"})
    )
    declined_tx = _record(response_code="05", auth_code=None)
    declined_tx = dataclasses.replace(
        declined_tx, response=Message("0210", {**declined_tx.response.fields, 39: "00"})
    )
    revs = generate_reversals((declined_tx, approved_tx), 1, 1000)
    assert [rev.original_index for rev in revs] == [1]


def test_batch_without_approved_gives_empty_tuple() -> None:
    records = tuple(_record(response_code="05", auth_code=None) for _ in range(4))
    assert generate_reversals(records, 1, 1000) == ()


def test_zero_per_mille_gives_empty_tuple() -> None:
    assert generate_reversals(_approved_batch(5), 1, 0) == ()


def test_full_per_mille_reverses_every_approved() -> None:
    revs = generate_reversals(_approved_batch(7), 5, 1000)
    assert [rev.original_index for rev in revs] == list(range(7))


@pytest.mark.parametrize(
    ("approved", "per_mille", "expected"),
    [
        (7, 999, 6),
        (1, 999, 0),
        (1, 1000, 1),
        (10, 500, 5),
        (10, 99, 0),
        (10, 100, 1),
        (10, 199, 1),
        (10, 200, 2),
        (3, 333, 0),
        (3, 334, 1),
        (3, 666, 1),
        (3, 667, 2),
    ],
)
def test_count_is_approved_times_per_mille_floor_division(
    approved: int, per_mille: int, expected: int
) -> None:
    assert len(generate_reversals(_approved_batch(approved), 1, per_mille)) == expected


def test_count_is_over_approved_not_over_the_whole_batch() -> None:
    # 12 registros, 6 aprobadas: 500 por mil -> 3 (sobre el total serian 6)
    assert len(generate_reversals(_mixed_batch(), 1, 500)) == 3


def test_chosen_are_distinct_and_ascending() -> None:
    for seed in range(5):
        indexes = [rev.original_index for rev in generate_reversals(_approved_batch(30), seed, 500)]
        assert len(indexes) == 15
        assert len(set(indexes)) == 15
        assert indexes == sorted(indexes)


def test_chosen_are_all_approved_with_a_partial_selection() -> None:
    records = _mixed_batch()
    for seed in range(10):
        for rev in generate_reversals(records, seed, 500):
            assert records[rev.original_index].transaction.response_code == "00"


def test_reversal_matches_its_own_original() -> None:
    records = tuple(
        _record(rrn=f"{index:012d}", amount=1000 + index, timestamp=datetime(2026, 3, 4, 5, index, 0))
        for index in range(20)
    )
    for rev in generate_reversals(records, 4, 500):
        original = records[rev.original_index]
        assert rev.request.fields[4] == f"{original.transaction.amount:012d}"
        assert rev.request.fields[37] == original.transaction.rrn
        assert rev.timestamp.minute == original.transaction.timestamp.minute + 1


# --- determinismo --------------------------------------------------------------------------


def test_same_arguments_same_result() -> None:
    records = _approved_batch(30)
    assert generate_reversals(records, 9, 400) == generate_reversals(records, 9, 400)


def test_seed_changes_the_selection() -> None:
    records = _approved_batch(30)
    selections = {
        tuple(rev.original_index for rev in generate_reversals(records, seed, 300))
        for seed in range(8)
    }
    assert len(selections) > 1


def test_global_random_state_is_irrelevant() -> None:
    records = _approved_batch(30)
    random.seed(1)
    first = generate_reversals(records, 9, 400)
    random.seed(2)
    random.random()
    assert generate_reversals(records, 9, 400) == first


def test_global_random_state_is_not_consumed() -> None:
    random.seed(5)
    expected = random.random()
    random.seed(5)
    generate_reversals(_approved_batch(30), 9, 400)
    assert random.random() == expected


def test_arguments_are_not_modified() -> None:
    records = _approved_batch(5)
    snapshot = [(dict(r.request.fields), dict(r.response.fields), r.request_wire) for r in records]
    generate_reversals(records, 1, 1000)
    assert [(dict(r.request.fields), dict(r.response.fields), r.request_wire) for r in records] == snapshot


def test_works_on_a_real_batch() -> None:
    batch = generate_batch(3, 200, datetime(2026, 3, 2))
    approved = sum(1 for r in batch if r.transaction.response_code == "00")
    revs = generate_reversals(batch, 3, 250)
    assert len(revs) == approved * 250 // 1000
    for rev in revs:
        assert batch[rev.original_index].transaction.response_code == "00"
        assert decode(rev.request_wire) == rev.request


# --- validacion ----------------------------------------------------------------------------


def _assert_invalid(parameter: str, *args: object) -> None:
    with pytest.raises(InvalidParameterError) as info:
        generate_reversals(*args)  # type: ignore[arg-type]
    assert info.value.parameter == parameter


@pytest.mark.parametrize(
    "records",
    [
        [_record()],
        (),
        None,
        "x",
        (_record(), "x"),
        (_record(), None),
        (1,),
    ],
)
def test_invalid_records(records: object) -> None:
    _assert_invalid("records", records, 1, 500)


def test_records_subclass_of_tuple_is_invalid() -> None:
    class SubTuple(tuple):  # type: ignore[type-arg]
        pass

    _assert_invalid("records", SubTuple((_record(),)), 1, 500)


def test_records_element_subclass_is_invalid() -> None:
    @dataclasses.dataclass(frozen=True)
    class SubRecord(BatchRecord):
        pass

    base = _record()
    sub = SubRecord(base.transaction, base.request, base.response, b"", b"")
    _assert_invalid("records", (sub,), 1, 500)


@pytest.mark.parametrize("seed", [True, False, 1.0, "1", None])
def test_invalid_seed(seed: object) -> None:
    _assert_invalid("seed", (_record(),), seed, 500)


@pytest.mark.parametrize("per_mille", [-1, 1001, True, False, 0.5, 500.0, "500", None])
def test_invalid_per_mille(per_mille: object) -> None:
    _assert_invalid("per_mille", (_record(),), 1, per_mille)


@pytest.mark.parametrize("per_mille", [0, 1, 999, 1000])
def test_per_mille_bounds_are_valid(per_mille: int) -> None:
    generate_reversals((_record(),), 1, per_mille)


def test_negative_and_large_seeds_are_valid() -> None:
    generate_reversals(_approved_batch(3), -5, 500)
    generate_reversals(_approved_batch(3), 2**70, 500)


def test_records_wins_over_seed_and_per_mille() -> None:
    _assert_invalid("records", (), True, 5000)


def test_seed_wins_over_per_mille() -> None:
    _assert_invalid("seed", (_record(),), True, 5000)


def test_validation_happens_before_any_codec_work(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(message: Message) -> bytes:
        raise AssertionError("no debe codificar")

    monkeypatch.setattr(reversals, "encode", boom)
    _assert_invalid("per_mille", (_record(),), 1, 1001)


# --- errores del colaborador y datos incoherentes ------------------------------------------


def _fail_encode_for_stans(monkeypatch: pytest.MonkeyPatch, stans: set[str], seen: list[str]) -> None:
    real_encode = reversals.encode

    def fake(message: Message) -> bytes:
        if message.mti == "0400":
            seen.append(message.fields[11])
        if message.fields[11] in stans:
            raise CodecError("falla simulada")
        return real_encode(message)

    monkeypatch.setattr(reversals, "encode", fake)


def test_codec_error_on_request_raises_batch_error_after_processing_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []
    _fail_encode_for_stans(monkeypatch, {"000007"}, seen)  # n = 5, posicion 1
    with pytest.raises(BatchError) as info:
        generate_reversals(_approved_batch(5), 1, 1000)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 5, 1)
    assert seen == ["000006", "000007", "000008", "000009", "000010"]


def test_codec_error_counts_each_failed_reversal_and_keeps_the_first_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fail_encode_for_stans(monkeypatch, {"000008", "000010"}, [])
    with pytest.raises(BatchError) as info:
        generate_reversals(_approved_batch(5), 1, 1000)
    assert (info.value.failed, info.value.total, info.value.first_index) == (2, 5, 2)


def test_codec_error_on_response_only_is_detected(monkeypatch: pytest.MonkeyPatch) -> None:
    real_encode = reversals.encode

    def fake(message: Message) -> bytes:
        if message.mti == "0410" and message.fields[11] == "000009":
            raise CodecError("falla simulada")
        return real_encode(message)

    monkeypatch.setattr(reversals, "encode", fake)
    with pytest.raises(BatchError) as info:
        generate_reversals(_approved_batch(5), 1, 1000)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 5, 3)


def test_both_messages_failing_count_once(monkeypatch: pytest.MonkeyPatch) -> None:
    _fail_encode_for_stans(monkeypatch, {"000007"}, [])
    with pytest.raises(BatchError) as info:
        generate_reversals(_approved_batch(5), 1, 1000)
    assert info.value.failed == 1


def test_total_is_the_number_of_reversals_not_of_records(monkeypatch: pytest.MonkeyPatch) -> None:
    _fail_encode_for_stans(monkeypatch, {"000013"}, [])  # n = 12, 3 reversos
    with pytest.raises(BatchError) as info:
        generate_reversals(_mixed_batch(), 1, 500)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 3, 0)


def test_codec_error_in_decode_raises_batch_error(monkeypatch: pytest.MonkeyPatch) -> None:
    real_decode = reversals.decode

    def fake(data: bytes) -> Message:
        message = real_decode(data)
        if message.mti == "0400" and message.fields[11] == "000008":
            raise CodecError("falla simulada")
        return message

    monkeypatch.setattr(reversals, "decode", fake)
    with pytest.raises(BatchError) as info:
        generate_reversals(_approved_batch(5), 1, 1000)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 5, 2)


def test_round_trip_mismatch_counts_as_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    real_decode = reversals.decode

    def fake(data: bytes) -> Message:
        message = real_decode(data)
        if message.mti == "0410" and message.fields[11] == "000006":
            return Message(message.mti, {})
        return message

    monkeypatch.setattr(reversals, "decode", fake)
    with pytest.raises(BatchError) as info:
        generate_reversals(_approved_batch(5), 1, 1000)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 5, 0)


def test_other_exceptions_propagate(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(message: Message) -> bytes:
        raise RuntimeError("otra")

    monkeypatch.setattr(reversals, "encode", boom)
    with pytest.raises(RuntimeError):
        generate_reversals(_approved_batch(2), 1, 1000)


@pytest.mark.parametrize("missing", [2, 3, 4, 7, 11, 32, 37, 41, 42, 49])
def test_missing_de_in_the_request_propagates_key_error(missing: int) -> None:
    record = _record()
    fields = {k: v for k, v in record.request.fields.items() if k != missing}
    broken = dataclasses.replace(record, request=Message("0200", fields))
    with pytest.raises(KeyError):
        generate_reversals((broken,), 1, 1000)


def test_missing_de_in_a_record_that_is_not_chosen_does_not_matter() -> None:
    record = _record(response_code="05", auth_code=None)
    fields = {k: v for k, v in record.request.fields.items() if k != 2}
    broken = dataclasses.replace(record, request=Message("0200", fields))
    assert generate_reversals((broken, _record()), 1, 1000)[0].original_index == 1
