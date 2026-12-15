"""generate_reversals con reintentos 0401/0411: cadenas, cantidades, STAN, hora, validacion y errores."""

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


def _chains(revs: tuple[ReversalRecord, ...]) -> dict[int, list[ReversalRecord]]:
    chains: dict[int, list[ReversalRecord]] = {}
    for rev in revs:
        chains.setdefault(rev.original_index, []).append(rev)
    return chains


def _retried(revs: tuple[ReversalRecord, ...]) -> dict[int, int]:
    """``{original_index: numero de reintentos}`` solo de las cadenas con algun 0401."""
    return {
        index: len(chain) - 1 for index, chain in _chains(revs).items() if len(chain) > 1
    }


def _selection(revs: tuple[ReversalRecord, ...]) -> list[tuple[int, str]]:
    """Registros elegidos y su causa, sin los reintentos (``retry`` no es una causa de eleccion)."""
    return [(rev.original_index, rev.cause) for rev in revs if rev.request.mti == "0400"]


# --- forma de una cadena reintentada (esperados escritos a mano) ---------------------------

BASE_FIELDS = {
    2: "9990000000000001",
    3: "010000",
    4: "000000012345",
    11: "000002",  # n = 1, p = 0
    32: "40000000009",
    37: "606005000123",
    41: "TERM0077",
    42: "MERCHANT0000042",
    49: "484",
    90: "0200" + "000123" + "0304050607" + "40000000009" + "00000000000",
}


def _fields_at(de7: str, de12: str, de13: str) -> dict[int, str]:
    return dict(sorted({**BASE_FIELDS, 7: de7, 12: de12, 13: de13}.items()))


def _full_retry_chain(seed: int = 1) -> tuple[ReversalRecord, ...]:
    """Cadena de una sola original con retry_per_mille 1000; el numero de reintentos sale de la semilla."""
    return generate_reversals((_record(),), seed, 0, 1000, 1000)


def _chain_with(retries: int) -> tuple[ReversalRecord, ...]:
    for seed in range(200):
        revs = _full_retry_chain(seed)
        if len(revs) == retries + 1:
            return revs
    raise AssertionError(f"ninguna semilla dio {retries} reintentos")


def test_chain_with_one_retry_has_exact_messages() -> None:
    zero, one = _chain_with(1)
    # momento = 05:06:07 + 30 s = 05:06:37; el 0401 numero 1 sale 30 s despues: 05:07:07
    assert zero.request == Message("0400", _fields_at("0304050637", "050637", "0304"))
    assert zero.response is None
    assert one.request == Message("0401", _fields_at("0304050707", "050707", "0304"))
    assert one.response == Message("0411", {**_fields_at("0304050707", "050707", "0304"), 39: "00"})


def test_chain_with_three_retries_has_exact_messages_and_times() -> None:
    chain = _chain_with(3)
    expected = [
        ("0304050637", "050637"),
        ("0304050707", "050707"),
        ("0304050737", "050737"),
        ("0304050807", "050807"),
    ]
    for rev, (de7, de12) in zip(chain, expected, strict=True):
        assert rev.request.fields == _fields_at(de7, de12, "0304")
    assert [rev.request.mti for rev in chain] == ["0400", "0401", "0401", "0401"]
    assert chain[-1].response == Message("0411", {**chain[-1].request.fields, 39: "00"})


def test_only_the_last_attempt_has_a_response() -> None:
    for retries in (1, 2, 3):
        chain = _chain_with(retries)
        assert [rev.response is None for rev in chain] == [True] * retries + [False]
        assert [rev.response_wire is None for rev in chain] == [True] * retries + [False]


def test_zero_four_hundred_of_a_retried_chain_has_no_response() -> None:
    chain = _chain_with(2)
    assert chain[0].request.mti == "0400"
    assert chain[0].response is None
    assert chain[0].response_wire is None


def test_intermediate_retries_have_no_response() -> None:
    chain = _chain_with(3)
    for rev in chain[1:-1]:
        assert rev.request.mti == "0401"
        assert rev.response is None
        assert rev.response_wire is None


def test_last_retry_response_is_0411_with_de39_00_and_the_same_fields() -> None:
    last = _chain_with(2)[-1]
    assert last.response is not None
    assert last.response.mti == "0411"
    assert last.response.fields[39] == "00"
    assert {k: v for k, v in last.response.fields.items() if k != 39} == last.request.fields
    assert list(last.response.fields) == sorted(last.response.fields)


def test_cause_is_retry_on_every_0401_and_timeout_on_the_0400() -> None:
    for retries in (1, 2, 3):
        chain = _chain_with(retries)
        assert chain[0].cause == "timeout"
        assert [rev.cause for rev in chain[1:]] == ["retry"] * retries


def test_record_timestamp_is_the_moment_of_each_attempt() -> None:
    chain = _chain_with(3)
    assert [rev.timestamp for rev in chain] == [
        datetime(2026, 3, 4, 5, 6, 37),
        datetime(2026, 3, 4, 5, 7, 7),
        datetime(2026, 3, 4, 5, 7, 37),
        datetime(2026, 3, 4, 5, 8, 7),
    ]


def test_retry_delay_is_thirty_seconds_times_the_attempt_number() -> None:
    chain = _chain_with(3)
    base = chain[0].timestamp
    assert [(rev.timestamp - base).total_seconds() for rev in chain] == [0, 30, 60, 90]


def test_retries_repeat_stan_and_de90_of_the_0400() -> None:
    for retries in (1, 2, 3):
        chain = _chain_with(retries)
        assert {rev.request.fields[11] for rev in chain} == {"000002"}
        assert len({rev.request.fields[90] for rev in chain}) == 1
        assert chain[0].request.fields[90] == BASE_FIELDS[90]
    last = _chain_with(3)[-1]
    assert last.response is not None
    assert last.response.fields[11] == "000002"
    assert last.response.fields[90] == BASE_FIELDS[90]


def test_de7_de12_de13_of_each_attempt_follow_its_own_moment() -> None:
    chain = _chain_with(3)
    for rev in chain:
        stamp = rev.timestamp
        assert rev.request.fields[7] == stamp.strftime("%m%d%H%M%S")
        assert rev.request.fields[12] == stamp.strftime("%H%M%S")
        assert rev.request.fields[13] == stamp.strftime("%m%d")


def test_retry_chain_crosses_midnight_with_the_attempt_moment() -> None:
    # 23:58:50 + 30 s = 23:59:20; reintentos 23:59:50, 00:00:20 (dia siguiente), 00:00:50
    record = _record(timestamp=datetime(2026, 3, 4, 23, 58, 50))
    for seed in range(200):
        revs = generate_reversals((record,), seed, 0, 1000, 1000)
        if len(revs) == 4:
            break
    else:
        raise AssertionError("ninguna semilla dio 3 reintentos")
    assert [rev.request.fields[13] for rev in revs] == ["0304", "0304", "0305", "0305"]
    assert [rev.request.fields[12] for rev in revs] == ["235920", "235950", "000020", "000050"]
    assert [rev.request.fields[7] for rev in revs][2] == "0305000020"


def test_every_message_is_encoded_and_round_trips() -> None:
    for retries in (1, 2, 3):
        for rev in _chain_with(retries):
            assert rev.request_wire == encode(rev.request)
            assert decode(rev.request_wire) == rev.request
            if rev.response is None:
                assert rev.response_wire is None
            else:
                assert rev.response_wire == encode(rev.response)
                assert decode(rev.response_wire) == rev.response


def test_fields_of_the_0401_are_in_ascending_order() -> None:
    for rev in _chain_with(3):
        assert list(rev.request.fields) == sorted(rev.request.fields)


def test_0401_has_no_de38_no_pos_data_and_no_de39_in_the_request() -> None:
    for rev in _chain_with(3):
        for number in (18, 22, 25, 38, 39):
            assert number not in rev.request.fields


def test_record_type_is_reversal_record() -> None:
    assert all(type(rev) is ReversalRecord for rev in _chain_with(2))


def test_a_chain_on_a_declined_original_has_the_same_shape() -> None:
    for seed in range(200):
        revs = generate_reversals((_declined(),), seed, 0, 1000, 1000)
        if len(revs) == 3:
            break
    else:
        raise AssertionError("ninguna semilla dio 2 reintentos")
    assert [rev.request.mti for rev in revs] == ["0400", "0401", "0401"]
    assert revs[-1].response is not None
    assert revs[-1].response.fields[39] == "00"


# --- numero de reintentos -------------------------------------------------------------------


def test_retry_counts_are_between_one_and_three_and_all_appear() -> None:
    revs = generate_reversals(_declined_batch(300), 7, 0, 1000, 1000)
    counts = _retried(revs)
    assert len(counts) == 300
    assert set(counts.values()) == {1, 2, 3}
    assert len(revs) == 300 + sum(counts.values())


@pytest.mark.parametrize("seed", range(5))
def test_no_chain_exceeds_three_retries(seed: int) -> None:
    revs = generate_reversals(_declined_batch(120), seed, 0, 1000, 1000)
    assert max(_retried(revs).values()) <= 3
    assert min(_retried(revs).values()) >= 1


# --- cantidades: base de calculo = timeouts elegidos ---------------------------------------


def test_zero_retry_per_mille_gives_no_0401() -> None:
    revs = generate_reversals(_mixed_batch(), 1, 500, 500, 0)
    assert all(rev.request.mti == "0400" for rev in revs)
    assert all(rev.response is not None for rev in revs)


def test_full_retry_per_mille_retries_every_timeout() -> None:
    revs = generate_reversals(_declined_batch(10), 2, 0, 1000, 1000)
    assert set(_retried(revs)) == set(range(10))


def test_retry_base_is_the_timeouts_not_the_whole_batch() -> None:
    # 12 registros, 6 cancelaciones y 4 timeouts (9 candidatas * 500 // 1000): 4 cadenas, no 12 ni 10
    revs = generate_reversals(_mixed_batch(), 6, 500, 500, 1000)
    timeouts = [rev for rev in revs if rev.cause == "timeout"]
    assert len(timeouts) == 4  # 9 candidatas * 500 // 1000
    assert len(_retried(revs)) == 4


@pytest.mark.parametrize(
    ("size", "per_mille", "timeout_per_mille", "retry_per_mille", "chains"),
    [
        (20, 0, 500, 500, 5),  # 10 timeouts -> 5 (no 10 sobre el lote)
        (20, 500, 500, 500, 2),  # 10 cancelaciones; 10 candidatas -> 5 timeouts -> 2
        (20, 500, 1000, 1000, 10),
        (20, 500, 1000, 0, 0),
        (20, 0, 1000, 999, 19),  # 20 * 999 // 1000
        (3, 0, 1000, 333, 0),  # 3 * 333 // 1000 = 0
        (3, 0, 1000, 334, 1),  # 3 * 334 // 1000 = 1
        (3, 0, 1000, 666, 1),
        (3, 0, 1000, 667, 2),
        (10, 0, 1000, 100, 1),
        (10, 0, 1000, 99, 0),
        (7, 0, 1000, 500, 3),
        (1, 0, 1000, 999, 0),
        (1, 0, 1000, 1000, 1),
        (10, 1000, 1000, 1000, 0),  # sin timeouts, nada que reintentar
    ],
)
def test_number_of_retried_chains(
    size: int, per_mille: int, timeout_per_mille: int, retry_per_mille: int, chains: int
) -> None:
    revs = generate_reversals(
        _approved_batch(size), 5, per_mille, timeout_per_mille, retry_per_mille
    )
    assert len(_retried(revs)) == chains
    assert sum(1 for rev in revs if rev.request.mti == "0400") == len(_selection(revs))


def test_cancellations_are_never_retried() -> None:
    for seed in range(15):
        revs = generate_reversals(_mixed_batch(), seed, 1000, 1000, 1000)
        voids = [index for index, cause in _selection(revs) if cause == "void"]
        assert voids  # hay cancelaciones
        assert not set(voids) & set(_retried(revs))


def test_a_void_only_run_has_no_retries_even_at_full_retry() -> None:
    revs = generate_reversals(_approved_batch(8), 3, 1000, 0, 1000)
    assert all(rev.request.mti == "0400" for rev in revs)
    assert {rev.cause for rev in revs} == {"void"}


def test_retried_chains_are_a_subset_of_the_timeouts() -> None:
    for seed in range(15):
        revs = generate_reversals(_mixed_batch(), seed, 500, 600, 500)
        timeouts = {index for index, cause in _selection(revs) if cause == "timeout"}
        assert set(_retried(revs)) <= timeouts


def test_which_chains_are_retried_depends_on_the_seed() -> None:
    records = _declined_batch(40)
    picks = {tuple(sorted(_retried(generate_reversals(records, s, 0, 1000, 300)))) for s in range(8)}
    assert len(picks) > 1


# --- la eleccion no depende de retry_per_mille ----------------------------------------------


@pytest.mark.parametrize("retry_per_mille", [0, 1, 333, 500, 999, 1000])
def test_changing_retry_per_mille_does_not_change_chosen_records_or_causes(
    retry_per_mille: int,
) -> None:
    records = _mixed_batch()
    for seed in range(12):
        base = generate_reversals(records, seed, 400, 600, 0)
        other = generate_reversals(records, seed, 400, 600, retry_per_mille)
        assert _selection(other) == _selection(base)


def test_selection_is_identical_across_retry_values_on_a_larger_batch() -> None:
    records = tuple(
        _record(rrn=f"{i:012d}") if i % 3 else _declined(rrn=f"{i:012d}") for i in range(90)
    )
    selections = {
        tuple(_selection(generate_reversals(records, 4, 300, 300, retry))) for retry in range(0, 1001, 125)
    }
    assert len(selections) == 1


def test_zero_retry_output_does_not_depend_on_other_retry_arguments_being_given() -> None:
    records = _mixed_batch()
    plain = generate_reversals(records, 9, 400, 400)
    assert plain == generate_reversals(records, 9, 400, 400, 0)
    assert plain == generate_reversals(records, 9, 400, 400, retry_per_mille=0)


def test_zero_retry_output_is_the_011_shape() -> None:
    revs = generate_reversals(_mixed_batch(), 1, 500, 500)
    assert len(revs) == 3 + 4
    for rev in revs:
        assert rev.request.mti == "0400"
        assert rev.response is not None and rev.response.mti == "0410"
        assert rev.cause in ("void", "timeout")


# --- orden de la salida y STAN --------------------------------------------------------------


def test_output_is_ordered_by_original_index_with_each_chain_contiguous() -> None:
    revs = generate_reversals(_declined_batch(30), 3, 0, 700, 1000)
    indexes = [rev.original_index for rev in revs]
    assert indexes == sorted(indexes)
    for chain in _chains(revs).values():
        mtis = [rev.request.mti for rev in chain]
        assert mtis[0] == "0400"
        assert set(mtis[1:]) <= {"0401"}
    # cada original aparece en un solo bloque contiguo
    seen: list[int] = []
    for index in indexes:
        if not seen or seen[-1] != index:
            assert index not in seen
            seen.append(index)


def test_original_index_repeats_only_inside_a_chain() -> None:
    revs = generate_reversals(_mixed_batch(), 2, 500, 500, 1000)
    counts = Counter(rev.original_index for rev in revs)
    for index, count in counts.items():
        if count > 1:
            assert index in _retried(revs)


def test_stan_of_the_0400_is_not_shifted_by_retries() -> None:
    records = _declined_batch(5)  # n = 5
    revs = generate_reversals(records, 1, 0, 1000, 1000)
    zero = [rev for rev in revs if rev.request.mti == "0400"]
    assert [rev.request.fields[11] for rev in zero] == [f"{5 + p + 1:06d}" for p in range(5)]
    assert len(revs) > 5


def test_stan_of_the_next_0400_ignores_the_retries_of_the_previous_chain() -> None:
    # sin reintentos: STAN 000007, 000008...; con ellos la segunda cadena sigue en 000007
    records = _declined_batch(6)
    base = generate_reversals(records, 1, 0, 1000, 0)
    retried = generate_reversals(records, 1, 0, 1000, 1000)
    zero = [rev.request.fields[11] for rev in retried if rev.request.mti == "0400"]
    assert zero == [rev.request.fields[11] for rev in base]
    assert len(retried) > len(base)


def test_each_chain_repeats_its_own_stan_and_stans_differ_between_chains() -> None:
    revs = generate_reversals(_declined_batch(8), 4, 0, 1000, 1000)
    per_chain = {index: {r.request.fields[11] for r in chain} for index, chain in _chains(revs).items()}
    assert all(len(stans) == 1 for stans in per_chain.values())
    assert len({next(iter(stans)) for stans in per_chain.values()}) == 8


def test_stan_counts_position_among_0400_over_both_causes_with_retries() -> None:
    records = _mixed_batch()  # n = 12
    revs = generate_reversals(records, 1, 500, 500, 1000)  # 3 + 4 cadenas
    zero = [rev for rev in revs if rev.request.mti == "0400"]
    assert [rev.request.fields[11] for rev in zero] == [f"{13 + p:06d}" for p in range(7)]


def test_stan_wraps_around_with_retries() -> None:
    big = (_declined(),) * 999_999
    revs = generate_reversals(big, 1, 0, 1, 1000)  # 999 timeouts, todos reintentados
    zero = [rev for rev in revs if rev.request.mti == "0400"]
    assert [zero[0].request.fields[11], zero[1].request.fields[11], zero[-1].request.fields[11]] == [
        "000001",
        "000002",
        "000999",
    ]


def test_retry_delay_is_independent_of_the_void_delay() -> None:
    # el retardo del 0401 cuenta desde el 0400 del timeout (30 s) y no depende de la cancelacion (60 s)
    records = (_record(timestamp=datetime(2026, 3, 4, 5, 0, 0)),)
    revs = generate_reversals(records, 1, 0, 1000, 1000)
    assert revs[0].timestamp == datetime(2026, 3, 4, 5, 0, 30)
    assert revs[1].timestamp == datetime(2026, 3, 4, 5, 1, 0)


# --- determinismo ---------------------------------------------------------------------------


def test_same_arguments_same_result_with_retries() -> None:
    records = _mixed_batch()
    assert generate_reversals(records, 9, 400, 600, 700) == generate_reversals(
        records, 9, 400, 600, 700
    )


def test_seed_changes_the_retry_counts() -> None:
    records = _declined_batch(40)
    results = {tuple(_retried(generate_reversals(records, s, 0, 1000, 1000)).values()) for s in range(6)}
    assert len(results) > 1


def test_global_random_state_is_irrelevant_and_not_consumed_with_retries() -> None:
    records = _mixed_batch()
    random.seed(1)
    first = generate_reversals(records, 9, 400, 600, 700)
    random.seed(2)
    random.random()
    assert generate_reversals(records, 9, 400, 600, 700) == first
    random.seed(5)
    expected = random.random()
    random.seed(5)
    generate_reversals(records, 9, 400, 600, 700)
    assert random.random() == expected


def test_arguments_are_not_modified_with_retries() -> None:
    records = _mixed_batch()
    snapshot = [
        (dict(r.request.fields), dict(r.response.fields), r.request_wire, r.transaction)
        for r in records
    ]
    generate_reversals(records, 1, 500, 500, 1000)
    assert [
        (dict(r.request.fields), dict(r.response.fields), r.request_wire, r.transaction)
        for r in records
    ] == snapshot
    assert len(records) == 12


def test_works_on_a_real_batch() -> None:
    batch = generate_batch(3, 200, datetime(2026, 3, 2))
    revs = generate_reversals(batch, 3, 250, 300, 500)
    selection = _selection(revs)
    timeouts = [index for index, cause in selection if cause == "timeout"]
    assert len(_retried(revs)) == len(timeouts) * 500 // 1000
    for rev in revs:
        assert decode(rev.request_wire) == rev.request
        if rev.response_wire is not None:
            assert rev.response is not None
            assert decode(rev.response_wire) == rev.response


# --- validacion (una sola tabla ordenada) --------------------------------------------------


def _assert_invalid(parameter: str, *args: object) -> None:
    with pytest.raises(InvalidParameterError) as info:
        generate_reversals(*args)  # type: ignore[arg-type]
    assert info.value.parameter == parameter


@pytest.mark.parametrize("value", [-1, 1001, True, False, 0.5, 500.0, "500", None])
def test_invalid_retry_per_mille(value: object) -> None:
    _assert_invalid("retry_per_mille", (_record(),), 1, 500, 500, value)


@pytest.mark.parametrize("value", [0, 1, 999, 1000])
def test_retry_per_mille_bounds_are_valid(value: int) -> None:
    generate_reversals((_record(),), 1, 500, 500, value)


def test_timeout_per_mille_wins_over_retry_per_mille() -> None:
    _assert_invalid("timeout_per_mille", (_record(),), 1, 500, 1001, 1001)


def test_per_mille_wins_over_retry_per_mille() -> None:
    _assert_invalid("per_mille", (_record(),), 1, 1001, 500, 1001)


def test_seed_wins_over_retry_per_mille() -> None:
    _assert_invalid("seed", (_record(),), True, 500, 500, 1001)


def test_records_wins_over_retry_per_mille() -> None:
    _assert_invalid("records", (), 1, 500, 500, 1001)


def test_retry_per_mille_is_validated_before_any_codec_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(message: Message) -> bytes:
        raise AssertionError("no debe codificar")

    monkeypatch.setattr(reversals, "encode", boom)
    _assert_invalid("retry_per_mille", (_record(),), 1, 500, 500, 1001)


def test_retry_per_mille_defaults_to_zero_and_can_be_given_by_keyword() -> None:
    records = _declined_batch(4)
    assert generate_reversals(records, 1, 0, 1000) == generate_reversals(records, 1, 0, 1000, 0)
    revs = generate_reversals(records, 1, per_mille=0, timeout_per_mille=1000, retry_per_mille=1000)
    assert len(_retried(revs)) == 4


# --- BatchError: posicion en la salida completa ---------------------------------------------


def _fail_encode_for_stans(monkeypatch: pytest.MonkeyPatch, stans: set[str]) -> None:
    real_encode = reversals.encode

    def fake(message: Message) -> bytes:
        if message.fields[11] in stans:
            raise CodecError("falla simulada")
        return real_encode(message)

    monkeypatch.setattr(reversals, "encode", fake)


def _fail_encode_for_mti(monkeypatch: pytest.MonkeyPatch, stan: str, mti: str) -> None:
    real_encode = reversals.encode

    def fake(message: Message) -> bytes:
        if message.fields[11] == stan and message.mti == mti:
            raise CodecError("falla simulada")
        return real_encode(message)

    monkeypatch.setattr(reversals, "encode", fake)


def _retry_counts_for(records: tuple[BatchRecord, ...], seed: int) -> dict[int, int]:
    return _retried(generate_reversals(records, seed, 0, 1000, 1000))


def test_first_index_is_the_output_position_not_the_original_index_nor_the_chain_ordinal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 3 declinadas y 3 aprobadas, todas con timeout: originales 0..5, ordinales (p) 0..5, n = 6.
    # La cadena de la original 4 (p = 4, STAN 000011) falla; las anteriores aportan 0401 a la salida.
    records = _declined_batch(3) + tuple(_record(rrn=f"{i:012d}") for i in range(3, 6))
    seed = next(
        s
        for s in range(500)
        if all(_retry_counts_for(records, s).get(i, 0) >= 1 for i in (0, 1, 2, 3))
        and _retry_counts_for(records, s).get(4, 0) >= 1
    )
    revs = generate_reversals(records, seed, 0, 1000, 1000)
    position = next(i for i, rev in enumerate(revs) if rev.original_index == 4)
    assert position not in (4,) and position > 4  # difiere del indice y del ordinal
    _fail_encode_for_stans(monkeypatch, {"000011"})
    with pytest.raises(BatchError) as info:
        generate_reversals(records, seed, 0, 1000, 1000)
    chain_length = len(_chains(revs)[4])
    assert info.value.first_index == position
    assert info.value.failed == chain_length
    assert info.value.total == len(revs)


def test_first_index_of_a_failing_0401_in_the_middle_of_a_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = _declined_batch(2)  # n = 2, STAN de las cadenas 000003 y 000004
    seed = next(s for s in range(500) if _retry_counts_for(records, s) == {0: 2, 1: 3})
    revs = generate_reversals(records, seed, 0, 1000, 1000)
    assert len(revs) == 3 + 4
    # solo el 0401 numero 2 de la primera cadena (la ultima: lleva la 0411) falla al codificar su 0411
    real_encode = reversals.encode

    def fake(message: Message) -> bytes:
        if message.mti == "0411" and message.fields[11] == "000003":
            raise CodecError("falla simulada")
        return real_encode(message)

    monkeypatch.setattr(reversals, "encode", fake)
    with pytest.raises(BatchError) as info:
        generate_reversals(records, seed, 0, 1000, 1000)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 7, 2)


def test_total_counts_the_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    records = _declined_batch(3)  # n = 3
    revs = generate_reversals(records, 1, 0, 1000, 1000)
    _fail_encode_for_stans(monkeypatch, {"000005"})  # tercera cadena
    with pytest.raises(BatchError) as info:
        generate_reversals(records, 1, 0, 1000, 1000)
    assert info.value.total == len(revs)
    assert info.value.total > 3


def test_a_failing_0400_makes_its_0401_fail_too_and_all_are_counted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = _declined_batch(4)  # n = 4
    revs = generate_reversals(records, 2, 0, 1000, 1000)
    chain_two = len(_chains(revs)[2])  # STAN de la cadena 2: 000007
    assert chain_two >= 2
    _fail_encode_for_stans(monkeypatch, {"000007"})
    with pytest.raises(BatchError) as info:
        generate_reversals(records, 2, 0, 1000, 1000)
    assert info.value.failed == chain_two
    assert info.value.total == len(revs)
    before = sum(len(_chains(revs)[i]) for i in (0, 1))
    assert info.value.first_index == before


def test_a_record_with_two_failed_messages_counts_once(monkeypatch: pytest.MonkeyPatch) -> None:
    records = _declined_batch(3)  # n = 3; sin reintentos cada registro tiene 0400 y 0410
    _fail_encode_for_stans(monkeypatch, {"000005"})  # falla la peticion y la respuesta de la cadena 1
    with pytest.raises(BatchError) as info:
        generate_reversals(records, 1, 0, 1000, 0)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 3, 1)


def test_the_last_0401_with_both_messages_failing_counts_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = _declined_batch(1)  # n = 1, STAN 000002
    seed = next(s for s in range(500) if _retry_counts_for(records, s) == {0: 1})
    real_encode = reversals.encode

    def fake(message: Message) -> bytes:
        if message.mti in ("0401", "0411"):
            raise CodecError("falla simulada")
        return real_encode(message)

    monkeypatch.setattr(reversals, "encode", fake)
    with pytest.raises(BatchError) as info:
        generate_reversals(records, seed, 0, 1000, 1000)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 2, 1)


def test_a_failing_response_0411_alone_fails_its_record(monkeypatch: pytest.MonkeyPatch) -> None:
    records = _declined_batch(1)
    seed = next(s for s in range(500) if _retry_counts_for(records, s) == {0: 2})
    _fail_encode_for_mti(monkeypatch, "000002", "0411")
    with pytest.raises(BatchError) as info:
        generate_reversals(records, seed, 0, 1000, 1000)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 3, 2)


def test_all_records_are_processed_before_batch_error(monkeypatch: pytest.MonkeyPatch) -> None:
    records = _declined_batch(3)
    seen: list[tuple[str, str]] = []
    real_encode = reversals.encode

    def fake(message: Message) -> bytes:
        seen.append((message.mti, message.fields[11]))
        if message.mti == "0400" and message.fields[11] == "000004":
            raise CodecError("falla simulada")
        return real_encode(message)

    monkeypatch.setattr(reversals, "encode", fake)
    with pytest.raises(BatchError):
        generate_reversals(records, 1, 0, 1000, 1000)
    assert {stan for _, stan in seen} == {"000004", "000005", "000006"}
    assert [stan for mti, stan in seen if mti == "0400"] == ["000004", "000005", "000006"]


def test_real_codec_error_in_the_original_fails_the_whole_chain() -> None:
    # DE 41 de 7 caracteres: el codec lo rechaza en el 0400 y en todos sus 0401
    good = tuple(_declined(rrn=f"{i:012d}") for i in range(3))
    bad_fields = {**good[1].request.fields, 41: "TERM077"}
    broken = (good[0], dataclasses.replace(good[1], request=Message("0200", bad_fields)), good[2])
    seed = next(s for s in range(500) if _retry_counts_for(good, s).get(1, 0) >= 2)
    expected = generate_reversals(good, seed, 0, 1000, 1000)
    chain_length = len(_chains(expected)[1])
    assert chain_length >= 3
    with pytest.raises(BatchError) as info:
        generate_reversals(broken, seed, 0, 1000, 1000)
    assert info.value.failed == chain_length
    assert info.value.total == len(expected)
    assert info.value.first_index == len(_chains(expected)[0])


def test_round_trip_mismatch_in_a_0401_counts_as_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    records = _declined_batch(1)
    seed = next(s for s in range(500) if _retry_counts_for(records, s) == {0: 1})
    real_decode = reversals.decode

    def fake(data: bytes) -> Message:
        message = real_decode(data)
        if message.mti == "0401":
            return Message(message.mti, {})
        return message

    monkeypatch.setattr(reversals, "decode", fake)
    with pytest.raises(BatchError) as info:
        generate_reversals(records, seed, 0, 1000, 1000)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 2, 1)


def test_codec_error_in_decode_of_a_0411_raises_batch_error(monkeypatch: pytest.MonkeyPatch) -> None:
    records = _declined_batch(1)
    seed = next(s for s in range(500) if _retry_counts_for(records, s) == {0: 1})
    real_decode = reversals.decode

    def fake(data: bytes) -> Message:
        message = real_decode(data)
        if message.mti == "0411":
            raise CodecError("falla simulada")
        return message

    monkeypatch.setattr(reversals, "decode", fake)
    with pytest.raises(BatchError) as info:
        generate_reversals(records, seed, 0, 1000, 1000)
    assert (info.value.failed, info.value.total, info.value.first_index) == (1, 2, 1)


def test_other_exceptions_propagate_with_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(message: Message) -> bytes:
        raise RuntimeError("otra")

    monkeypatch.setattr(reversals, "encode", boom)
    with pytest.raises(RuntimeError):
        generate_reversals(_declined_batch(2), 1, 0, 1000, 1000)


# --- KeyError: solo en elegidos y gana siempre ---------------------------------------------


def _without(record: BatchRecord, number: int) -> BatchRecord:
    fields = {k: v for k, v in record.request.fields.items() if k != number}
    return dataclasses.replace(record, request=Message("0200", fields))


@pytest.mark.parametrize("missing", [2, 3, 4, 7, 11, 32, 37, 41, 42, 49])
def test_missing_de_in_a_retried_original_propagates_key_error(missing: int) -> None:
    with pytest.raises(KeyError):
        generate_reversals((_without(_declined(), missing),), 1, 0, 1000, 1000)


def test_missing_de_in_a_record_that_is_not_chosen_does_not_matter_with_retries() -> None:
    broken = _without(_declined(), 2)
    revs = generate_reversals((broken, _record()), 1, 1000, 0, 1000)
    assert [rev.original_index for rev in revs] == [1]
    assert generate_reversals((broken,), 1, 0, 500, 1000) == ()


def test_key_error_wins_over_a_batch_error_with_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    records = (_declined(rrn="000000000001"), _without(_declined(rrn="000000000002"), 32))
    _fail_encode_for_stans(monkeypatch, {"000003"})
    with pytest.raises(KeyError):
        generate_reversals(records, 1, 0, 1000, 1000)
