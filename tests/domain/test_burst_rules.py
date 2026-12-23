"""Reglas de la ráfaga: choose_bursts, burst_record y el parámetro taken de choose_frauds (spec 030)."""

import random
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from iso8583sim.domain.batch import BatchRecord, FraudLabel
from iso8583sim.domain.fraud import (
    BURST,
    BURST_MAX_SIZE,
    BURST_MIN_SIZE,
    BURST_WINDOW,
    FraudRates,
    burst_record,
    choose_bursts,
    choose_frauds,
)
from iso8583sim.features.generation import (
    ACCEPTORS,
    Channel,
    MIN_AMOUNT,
    InvalidParameterError,
    build_card_pool,
    draw_amount,
)
from iso8583sim.usecases.batch import generate_batch

START = datetime(2026, 3, 1)
POOL = build_card_pool(3)
BASE = generate_batch(3, 40, START)
POS = next(a for a in ACCEPTORS if a.channel is Channel.POS)
ECOM = next(a for a in ACCEPTORS if a.channel is Channel.ECOM)
ATM = next(a for a in ACCEPTORS if a.channel is Channel.ATM)
ACCEPTOR = {"P": POS, "E": ECOM, "A": ATM}


def timeline(spec: list[tuple[int, str]]) -> tuple[BatchRecord, ...]:
    """Registros mínimos: ``(segundos desde el inicio, 'P'|'E'|'A')``, tarjetas rotando en el pool."""
    records = []
    for position, (seconds, kind) in enumerate(spec):
        record = BASE[position % len(BASE)]
        transaction = replace(
            record.transaction,
            timestamp=START + timedelta(seconds=seconds),
            acceptor=ACCEPTOR[kind],
            card=POOL[position % len(POOL)],
            amount=1000 + position,
        )
        records.append(replace(record, transaction=transaction))
    return tuple(records)


def dense(count: int, kind: str = "P") -> tuple[BatchRecord, ...]:
    return timeline([(index * 10, kind) for index in range(count)])


def model(records, seed, per_mille):
    """Modelo escrito aparte: recorre todo el lote por candidato, sin atajos."""
    rng = random.Random(f"burst:{seed}")
    wanted = len(records) * per_mille // 1000
    if wanted in (1, 2):
        return "bajo"
    ok = [i for i, r in enumerate(records) if r.transaction.acceptor.channel != Channel.ATM]
    order = rng.sample(ok, len(ok))
    out = {}
    for cand in order:
        if wanted - len(out) == 0:
            break
        if cand in out:
            continue
        end = records[cand].transaction.timestamp + timedelta(minutes=10)
        pool = [
            j
            for j in ok
            if j > cand and j not in out and records[j].transaction.timestamp <= end
        ]
        left = wanted - len(out)
        sizes = [
            s
            for s in (3, 4, 5)
            if s - 1 <= len(pool) and (left == s or left - s >= 3)
        ]
        if not sizes:
            continue
        size = rng.choice(sizes)
        picked = sorted(rng.sample(pool, size - 1))
        card = records[cand].transaction.card
        out[cand] = (card, records[cand].transaction.amount)
        for j in picked:
            out[j] = (card, draw_amount(rng, card, records[j].transaction.acceptor.channel))
    return out if len(out) >= wanted else ("corto", len(out))


@pytest.fixture(scope="module")
def big() -> tuple[BatchRecord, ...]:
    return generate_batch(11, 1500, START, 1)


@pytest.mark.parametrize("seed", [1, 2, 3, 99])
@pytest.mark.parametrize("per_mille", [0, 10, 40, 100])
def test_matches_model(big, seed, per_mille) -> None:
    expected = model(big, seed, per_mille)
    assert isinstance(expected, dict)
    assert choose_bursts(big, seed, per_mille) == expected
    assert len(expected) == len(big) * per_mille // 1000


def test_constants() -> None:
    assert (BURST, BURST_MIN_SIZE, BURST_MAX_SIZE) == ("burst", 3, 5)
    assert BURST_WINDOW == timedelta(minutes=10)
    assert FraudRates() == FraudRates(0, 0) and FraudRates(4, 5).burst == 5


def test_each_burst_meets_measurable_condition() -> None:
    # grupos de 3 compras separados por horas: cada ráfaga solo puede salir de un grupo
    spec = [(group * 100_000 + step * 120, "P") for group in range(10) for step in range(3)]
    records = timeline(spec)
    for seed in range(1, 8):
        result = choose_bursts(records, seed, 400)
        assert len(result) == 12
        for group in range(10):
            members = [i for i in result if i // 3 == group]
            assert len(members) in (0, 3)
            if members:
                assert BURST_MIN_SIZE <= len(members) <= BURST_MAX_SIZE
                assert len({result[i][0].pan for i in members}) == 1
                times = [records[i].transaction.timestamp for i in members]
                assert max(times) - min(times) <= BURST_WINDOW
                assert result[members[0]][0] == records[members[0]].transaction.card


def test_atm_is_never_used() -> None:
    records = timeline([(i * 10, "A" if i % 2 == 0 else "P") for i in range(40)])
    for seed in range(1, 8):
        result = choose_bursts(records, seed, 100)
        assert all(records[i].transaction.acceptor.channel is not Channel.ATM for i in result)
    only_atm = dense(40, "A")
    with pytest.raises(InvalidParameterError) as info:
        choose_bursts(only_atm, 1, 100)
    assert "se armaron 0" in str(info.value)


def test_atm_is_not_a_first_purchase_nor_a_follower() -> None:
    # tres compras POS y un cajero entre ellas: el cajero nunca entra
    records = timeline([(0, "P"), (10, "A"), (20, "P"), (30, "P")] + [(100_000, "A")] * 6)
    for seed in range(1, 10):
        result = choose_bursts(records, seed, 300)  # 10 * 300 // 1000 = 3
        assert sorted(result) == [0, 2, 3]


@pytest.mark.parametrize(("gap", "fits"), [(600, True), (601, False)])
def test_window_is_600_seconds_inclusive(gap, fits) -> None:
    records = timeline([(0, "P"), (gap // 2, "P"), (gap, "P")] + [(10**6 + i, "A") for i in range(7)])
    if fits:
        assert sorted(choose_bursts(records, 1, 300)) == [0, 1, 2]
    else:
        with pytest.raises(InvalidParameterError):
            choose_bursts(records, 1, 300)


def test_window_counts_from_first_purchase_not_from_previous() -> None:
    # cada compra está a 5 minutos de la anterior, pero la tercera está a 10 min 10 s de la primera
    records = timeline([(0, "P"), (300, "P"), (610, "P")] + [(10**6 + i, "A") for i in range(7)])
    with pytest.raises(InvalidParameterError) as info:
        choose_bursts(records, 1, 300)
    assert "se armaron 0" in str(info.value)


def test_followers_are_later_purchases_only() -> None:
    # sin compras posteriores a la tercera no hay ráfaga con esa de primera
    records = timeline([(0, "P"), (10, "P"), (20, "P")] + [(10**6 + i, "A") for i in range(7)])
    assert sorted(choose_bursts(records, 4, 300)) == [0, 1, 2]


@pytest.mark.parametrize("wanted", range(3, 12))
def test_sizes_3_to_11_never_leave_incomplete_burst(wanted) -> None:
    records = dense(wanted * 10)
    for seed in range(1, 6):
        result = choose_bursts(records, seed, 100)
        assert len(result) == wanted
        assert result == model(records, seed, 100)


@pytest.mark.parametrize(("count", "per_mille", "wanted"), [(199, 15, 2), (120, 50, 6), (100, 99, 9)])
def test_rounding_goes_down(count, per_mille, wanted) -> None:
    records = dense(count)
    if wanted == 2:
        with pytest.raises(InvalidParameterError) as info:
            choose_bursts(records, 1, per_mille)
        assert str(info.value) == "una ráfaga necesita al menos 3 transacciones y la tasa da 2"
    else:
        assert len(choose_bursts(records, 1, per_mille)) == wanted


def test_zero_gives_empty_and_one_or_two_is_error() -> None:
    assert choose_bursts(dense(100), 1, 0) == {}
    for count, wanted in ((100, 1), (200, 2)):
        with pytest.raises(InvalidParameterError) as info:
            choose_bursts(dense(count), 1, 10)
        assert info.value.parameter == "burst_per_mille"
        assert str(info.value) == (
            f"una ráfaga necesita al menos 3 transacciones y la tasa da {wanted}"
        )


def test_short_error_message_and_parameter() -> None:
    records = timeline([(i * 10_000, "P") for i in range(100)])
    with pytest.raises(InvalidParameterError) as info:
        choose_bursts(records, 1, 100)
    assert info.value.parameter == "burst_per_mille"
    assert str(info.value) == (
        "no hay compras bastante juntas para 10 fraudes en ráfaga (se armaron 0)"
    )


def test_partial_count_is_reported() -> None:
    # solo hay 3 compras juntas; se piden 6 -> se armaron 3
    spec = [(i * 10, "P") for i in range(3)] + [(10**6 + i * 10_000, "P") for i in range(57)]
    with pytest.raises(InvalidParameterError) as info:
        choose_bursts(timeline(spec), 1, 100)
    assert str(info.value).endswith("para 6 fraudes en ráfaga (se armaron 3)")


def test_own_random_stream_depends_on_seed(big) -> None:
    assert choose_bursts(big, 1, 50) != choose_bursts(big, 2, 50)
    assert choose_bursts(big, 1, 50) == choose_bursts(big, 1, 50)


def test_first_keeps_card_and_amount_and_followers_take_first_card() -> None:
    records = timeline([(i * 10, "P") for i in range(3)] + [(10**6 + i, "A") for i in range(7)])
    result = choose_bursts(records, 8, 300)
    assert sorted(result) == [0, 1, 2]
    assert result[0] == (records[0].transaction.card, records[0].transaction.amount)
    for index in (1, 2):
        assert result[index][0] == records[0].transaction.card
        assert result[index][0] != records[index].transaction.card
        assert MIN_AMOUNT <= result[index][1] <= 1_000_000 * 18


def test_large_batch_is_fast() -> None:
    import time

    records = timeline([(index * 27, "P") for index in range(100_000)])
    began = time.perf_counter()
    choose_bursts(records, 1, 100)
    assert time.perf_counter() - began < 3


@pytest.mark.parametrize("index", [0, 5])
def test_burst_record_both_currencies(index) -> None:
    record = BASE[index]
    for card in (next(c for c in POOL if c.issuer.country == "840"),
                 next(c for c in POOL if c.issuer.country == "484")):
        new = burst_record(record, card, 4321)
        assert new.transaction.card == card
        assert new.transaction.amount == 4321
        assert new.transaction.currency == ("840" if card.issuer.country == "840" else "484")
        assert new.label == FraudLabel(True, BURST)
        assert new.request.fields[2] == card.pan
        assert new.request.fields[4] == f"{4321:012d}"
        assert new.request.fields[49] == new.transaction.currency
        assert new.response.fields[49] == new.transaction.currency
        assert new.request_wire == record.request_wire
        assert new.response_wire == record.response_wire
        assert new.transaction.timestamp == record.transaction.timestamp
        assert new.transaction.stan == record.transaction.stan
        assert new.transaction.rrn == record.transaction.rrn
        assert new.transaction.acceptor == record.transaction.acceptor


def test_taken_excluded_from_choose_frauds(big) -> None:
    assert choose_frauds(big, 4, 50) == choose_frauds(big, 4, 50, frozenset())
    taken = frozenset(choose_bursts(big, 4, 50))
    result = choose_frauds(big, 4, 50, taken)
    assert not set(result) & taken
    assert len(result) == 75


def test_taken_does_not_count_in_error_message() -> None:
    records = timeline([(i, "P") for i in range(10)])
    taken = frozenset(range(6))
    with pytest.raises(InvalidParameterError) as info:
        choose_frauds(records, 1, 700, taken)
    assert str(info.value) == "no hay registros POS o ECOM para 7 fraudes (hay 4)"
