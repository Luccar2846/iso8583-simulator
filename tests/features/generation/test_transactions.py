"""Pruebas del generador de transacciones sintéticas."""

import dataclasses
import math
import os
import random
import statistics
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from iso8583sim.features.generation import (
    ACCEPTORS,
    AMOUNT_SCALE,
    ATM_AMOUNT_WEIGHTS,
    ATM_AMOUNTS,
    CHANNEL_WEIGHTS,
    CONDITION_CODE,
    CURRENCY_BY_COUNTRY,
    ECOM_MEDIAN,
    ECOM_SIGMA,
    HOUR_WEIGHTS,
    MAX_AMOUNT,
    MAX_BATCH_SIZE,
    MAX_WINDOW_DAYS,
    MIN_AMOUNT,
    POS_ENTRY_MODES,
    POS_MEDIAN,
    POS_SIGMA,
    PROCESSING_CODE,
    RESPONSE_WEIGHTS,
    Channel,
    InvalidParameterError,
    Transaction,
    build_card_pool,
    generate_transactions,
)

START = datetime(2026, 3, 2)
POOL = build_card_pool(42)
N = 20_000
DAYS = 7

# Esperados escritos aparte de las constantes del paquete.
HOURS = (1, 1, 1, 1, 1, 2, 4, 8, 12, 14, 15, 16, 18, 16, 14, 14, 15, 16, 16, 14, 10, 6, 3, 2)
RESPONSES = {"00": 940, "51": 30, "05": 12, "91": 8, "55": 5, "61": 2, "96": 3}
ATM_TABLE = {
    "840": (2000, 4000, 6000, 10000, 20000),
    "484": (20000, 50000, 100000, 200000, 300000),
}
ATM_PESOS = (20, 25, 15, 30, 10)


def within(observed, n, p):
    return abs(observed - n * p) <= 5 * math.sqrt(n * p * (1 - p)) + 1


@pytest.fixture(scope="module")
def batch():
    return generate_transactions(POOL, 1, N, START, DAYS)


def _call(**overrides):
    args = {"pool": POOL, "seed": 1, "count": 5, "start": START, "days": 2}
    args.update(overrides)
    return generate_transactions(**args)


def _rejected(parameter, **overrides):
    with pytest.raises(InvalidParameterError) as info:
        _call(**overrides)
    assert info.value.parameter == parameter


# a. Forma y constantes


def test_constants_match_spec():
    assert MAX_BATCH_SIZE == 100_000
    assert MAX_WINDOW_DAYS == 31
    assert (MIN_AMOUNT, MAX_AMOUNT) == (500, 1_000_000)
    assert CHANNEL_WEIGHTS == ((Channel.POS, 70), (Channel.ATM, 10), (Channel.ECOM, 20))
    assert HOUR_WEIGHTS == HOURS
    assert dict(RESPONSE_WEIGHTS) == RESPONSES
    assert len(RESPONSE_WEIGHTS) == 7
    assert CURRENCY_BY_COUNTRY == {"840": "840", "484": "484"}
    assert AMOUNT_SCALE == {"840": 1, "484": 18}
    assert (POS_MEDIAN, POS_SIGMA) == (3000, 1.0)
    assert (ECOM_MEDIAN, ECOM_SIGMA) == (4500, 1.2)
    assert ATM_AMOUNTS == ATM_TABLE
    assert ATM_AMOUNT_WEIGHTS == ATM_PESOS
    assert POS_ENTRY_MODES == (("051", 70), ("071", 25), ("021", 5))
    assert PROCESSING_CODE == {
        Channel.POS: "000000",
        Channel.ATM: "010000",
        Channel.ECOM: "000000",
    }
    assert CONDITION_CODE == {Channel.POS: "00", Channel.ATM: "00", Channel.ECOM: "59"}


def test_batch_shape(batch):
    assert type(batch) is tuple
    assert len(batch) == N
    assert all(type(tx) is Transaction for tx in batch)
    pans = {card.pan for card in POOL}
    assert all(tx.card.pan in pans for tx in batch)
    assert all(tx.acceptor in ACCEPTORS for tx in batch)


def test_transaction_is_immutable(batch):
    with pytest.raises(dataclasses.FrozenInstanceError):
        batch[0].amount = 1  # type: ignore[misc]
    names = [field.name for field in dataclasses.fields(Transaction)]
    assert names == [
        "timestamp",
        "card",
        "acceptor",
        "amount",
        "currency",
        "processing_code",
        "pos_entry_mode",
        "pos_condition_code",
        "stan",
        "rrn",
        "response_code",
        "auth_code",
    ]


def test_fields_fit_codec_profile(batch):
    def digits(text, length):
        return len(text) == length and text.isascii() and text.isdigit()

    for tx in batch:
        assert digits(tx.stan, 6)
        assert digits(tx.rrn, 12)
        assert digits(tx.processing_code, 6)
        assert digits(tx.pos_entry_mode, 3)
        assert digits(tx.pos_condition_code, 2)
        assert digits(tx.currency, 3)
        assert digits(tx.response_code, 2)
        assert 1 <= tx.amount <= 999_999_999_999
        assert tx.auth_code is None or digits(tx.auth_code, 6)


# b. Ventana y orden


def test_window_and_order(batch):
    end = START + timedelta(days=DAYS)
    assert all(START <= tx.timestamp < end for tx in batch)
    assert all(tx.timestamp.tzinfo is None for tx in batch)
    assert all(tx.timestamp.microsecond == 0 for tx in batch)
    stamps = [tx.timestamp for tx in batch]
    assert stamps == sorted(stamps)


def test_days_uniform(batch):
    counts = Counter((tx.timestamp - START).days for tx in batch)
    assert sorted(counts) == list(range(DAYS))
    for day in range(DAYS):
        assert within(counts[day], N, 1 / DAYS)


def test_hour_profile(batch):
    counts = Counter(tx.timestamp.hour for tx in batch)
    assert sum(HOURS) == 220
    for hour in range(24):
        assert within(counts[hour], N, HOURS[hour] / 220)
    daytime = sum(counts[hour] for hour in range(6, 22))
    assert daytime > 0.9 * N


def test_minutes_and_seconds_present(batch):
    assert {tx.timestamp.minute for tx in batch} == set(range(60))
    assert {tx.timestamp.second for tx in batch} == set(range(60))


# c. Tarjetas y aceptadores


def test_card_activity_skew(batch):
    ranked = sorted(POOL, key=lambda card: card.activity, reverse=True)
    top = {card.pan for card in ranked[: len(POOL) // 10]}
    share = sum(card.activity for card in ranked[: len(POOL) // 10]) / sum(
        card.activity for card in POOL
    )
    assert share > 0.3
    observed = sum(1 for tx in batch if tx.card.pan in top)
    assert within(observed, N, share)


def test_card_usage(batch):
    per_card = Counter(tx.card.pan for tx in batch)
    assert len(per_card) > len(POOL) / 2
    assert max(per_card.values()) >= 20


def test_channel_mix(batch):
    counts = Counter(tx.acceptor.channel for tx in batch)
    for channel, weight in ((Channel.POS, 0.7), (Channel.ATM, 0.1), (Channel.ECOM, 0.2)):
        assert within(counts[channel], N, weight)


def test_acceptors_uniform_within_channel(batch):
    for channel in Channel:
        members = [a for a in ACCEPTORS if a.channel is channel]
        total = sum(1 for tx in batch if tx.acceptor.channel is channel)
        counts = Counter(tx.acceptor for tx in batch if tx.acceptor.channel is channel)
        assert set(counts) == set(members)
        for acceptor in members:
            assert within(counts[acceptor], total, 1 / len(members))


# d. Moneda, importes y códigos


def test_currency_follows_issuer_country(batch):
    expected = {"840": "840", "484": "484"}
    assert all(tx.currency == expected[tx.card.issuer.country] for tx in batch)
    assert {tx.currency for tx in batch} == {"840", "484"}


def test_codes_by_channel(batch):
    for tx in batch:
        channel = tx.acceptor.channel
        if channel is Channel.ATM:
            assert (tx.processing_code, tx.pos_entry_mode, tx.pos_condition_code) == (
                "010000",
                "051",
                "00",
            )
        elif channel is Channel.ECOM:
            assert (tx.processing_code, tx.pos_entry_mode, tx.pos_condition_code) == (
                "000000",
                "010",
                "59",
            )
        else:
            assert tx.processing_code == "000000"
            assert tx.pos_condition_code == "00"
            assert tx.pos_entry_mode in {"051", "071", "021"}


def test_pos_entry_mode_mix(batch):
    pos = [tx for tx in batch if tx.acceptor.channel is Channel.POS]
    counts = Counter(tx.pos_entry_mode for tx in pos)
    for mode, weight in (("051", 0.70), ("071", 0.25), ("021", 0.05)):
        assert within(counts[mode], len(pos), weight)


def test_atm_amounts_from_table_with_weights(batch):
    for currency in ("840", "484"):
        atm = [
            tx.amount
            for tx in batch
            if tx.acceptor.channel is Channel.ATM and tx.currency == currency
        ]
        counts = Counter(atm)
        assert set(counts) == set(ATM_TABLE[currency])
        for amount, weight in zip(ATM_TABLE[currency], ATM_PESOS, strict=True):
            assert within(counts[amount], len(atm), weight / sum(ATM_PESOS))


@pytest.mark.parametrize(
    ("channel", "currency", "median", "tolerance"),
    [
        (Channel.POS, "840", 3000, 0.12),
        (Channel.POS, "484", 54_000, 0.12),
        (Channel.ECOM, "840", 4500, 0.25),
        (Channel.ECOM, "484", 81_000, 0.25),
    ],
)
def test_lognormal_amounts(batch, channel, currency, median, tolerance):
    amounts = [
        tx.amount
        for tx in batch
        if tx.acceptor.channel is channel and tx.currency == currency
    ]
    assert len(amounts) > 500
    observed = statistics.median(amounts)
    assert abs(observed - median) <= tolerance * median
    assert statistics.mean(amounts) > 1.3 * observed
    cap = {"840": 1_000_000, "484": 18_000_000}[currency]
    assert all(500 <= amount <= cap for amount in amounts)


def test_amount_floor_is_applied(batch):
    floor = [
        tx
        for tx in batch
        if tx.acceptor.channel is Channel.POS and tx.currency == "840" and tx.amount == 500
    ]
    assert len(floor) >= 100


def test_amount_cap_is_applied():
    pool = tuple(dataclasses.replace(card, spend_factor=50.0) for card in build_card_pool(42))
    amounts: dict[str, list[int]] = {"840": [], "484": []}
    for tx in generate_transactions(pool, 42, 5000, datetime(2026, 3, 1)):
        amounts[tx.currency].append(tx.amount)
    for currency, cap in (("840", 1_000_000), ("484", 18_000_000)):
        assert max(amounts[currency]) == cap
        assert amounts[currency].count(cap) >= 5


# e. Respuestas


def test_response_mix(batch):
    counts = Counter(tx.response_code for tx in batch)
    assert set(counts) == set(RESPONSES)
    for code, weight in RESPONSES.items():
        assert within(counts[code], N, weight / 1000)


def test_auth_code_iff_approved(batch):
    for tx in batch:
        assert (tx.auth_code is not None) == (tx.response_code == "00")


# f. STAN y RRN


def test_stan_sequence(batch):
    assert [tx.stan for tx in batch] == [f"{i:06d}" for i in range(1, N + 1)]


def test_rrn_formula_and_uniqueness(batch):
    for tx in batch:
        expected = f"{tx.timestamp.year % 10}{tx.timestamp:%j}{tx.timestamp:%H}{tx.stan}"
        assert tx.rrn == expected
    assert len({tx.rrn for tx in batch}) == N


# g. Determinismo

_DIGEST_SCRIPT = """
import hashlib
from datetime import datetime
from iso8583sim.features.generation import build_card_pool, generate_transactions

pool = build_card_pool(7, 200)
batch = generate_transactions(pool, 9, 500, datetime(2026, 3, 2), 3)
text = "\\n".join(
    "|".join(
        [
            tx.timestamp.isoformat(),
            tx.card.pan,
            tx.acceptor.merchant_id,
            tx.acceptor.terminal_id,
            str(tx.amount),
            tx.currency,
            tx.processing_code,
            tx.pos_entry_mode,
            tx.pos_condition_code,
            tx.stan,
            tx.rrn,
            tx.response_code,
            str(tx.auth_code),
        ]
    )
    for tx in batch
)
digest = hashlib.sha256(text.encode("ascii")).hexdigest()
"""


def test_same_arguments_same_batch():
    assert _call(count=300, days=3) == _call(count=300, days=3)


def test_other_seed_other_batch():
    assert _call(seed=1, count=300) != _call(seed=2, count=300)


def test_global_random_state_is_irrelevant():
    random.seed(1)
    first = _call(count=300, days=3)
    random.seed(2)
    second = _call(count=300, days=3)
    assert first == second


def test_digest_is_stable_across_processes(tmp_path):
    namespace: dict = {}
    exec(_DIGEST_SCRIPT, namespace)
    expected = namespace["digest"]
    assert len(expected) == 64
    script = _DIGEST_SCRIPT + "\nprint(digest)\n"
    for hash_seed in ("0", "12345"):
        env = dict(os.environ, PYTHONHASHSEED=hash_seed)
        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            env=env,
            cwd=tmp_path,
            check=True,
        )
        assert result.stdout.strip() == expected


# h. Parámetros inválidos


@pytest.mark.parametrize(
    "value",
    [(), [], None, "x", (object(),), list(POOL[:3])],
    ids=["tupla vacía", "lista vacía", "None", "str", "elemento no Card", "lista de Card"],
)
def test_invalid_pool(value):
    _rejected("pool", pool=value)


@pytest.mark.parametrize("value", [1.0, "1", None, True])
def test_invalid_seed(value):
    _rejected("seed", seed=value)


@pytest.mark.parametrize("value", [0, -1, 100_001, True, 1.0, "1", None])
def test_invalid_count(value):
    _rejected("count", count=value)


@pytest.mark.parametrize(
    "value",
    [
        None,
        "2026-03-02",
        datetime(2026, 3, 2, 1),
        datetime(2026, 3, 2, 0, 0, 1),
        datetime(2026, 3, 2, tzinfo=timezone.utc),
    ],
)
def test_invalid_start(value):
    _rejected("start", start=value)


@pytest.mark.parametrize("value", [0, -1, 32, True, 1.0, "1", None])
def test_invalid_days(value):
    _rejected("days", days=value)


def test_pool_wins_when_several_are_invalid():
    _rejected("pool", pool=[], seed="x", count=0, start=None, days=0)


def test_accepted_limits():
    assert len(_call(count=1, days=1)) == 1
    assert len(_call(count=MAX_BATCH_SIZE, days=31)) == MAX_BATCH_SIZE


# i. Propiedad


@settings(max_examples=50, deadline=None)
@given(
    seed=st.integers(min_value=0, max_value=2**64 - 1),
    count=st.integers(min_value=1, max_value=100),
    days=st.integers(min_value=1, max_value=31),
)
def test_batch_properties(seed, count, days):
    result = generate_transactions(POOL, seed, count, START, days)
    assert len(result) == count
    stamps = [tx.timestamp for tx in result]
    assert stamps == sorted(stamps)
    assert all(START <= stamp < START + timedelta(days=days) for stamp in stamps)
    assert [tx.stan for tx in result] == [f"{i:06d}" for i in range(1, count + 1)]
    assert all((tx.auth_code is not None) == (tx.response_code == "00") for tx in result)
