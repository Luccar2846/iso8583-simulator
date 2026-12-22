"""Pruebas del perfil de gasto: forma, flujo de azar propio y monto que sigue al perfil."""

import dataclasses
import hashlib
import math
import os
import random
import statistics
import subprocess
import sys
from datetime import datetime

import pytest

import iso8583sim.features.generation as generation
from iso8583sim.features.generation import (
    AMOUNT_SCALE,
    ECOM_MEDIAN,
    ECOM_SIGMA,
    MAX_AMOUNT,
    MIN_AMOUNT,
    POS_MEDIAN,
    POS_SIGMA,
    SPEND_CAP,
    SPEND_SIGMA,
    Card,
    Channel,
    build_card_pool,
    generate_transactions,
)

START = datetime(2026, 3, 1)


def _profile_model(seed, size):
    rng = random.Random(f"spend:{seed}")
    return [min(max(rng.lognormvariate(0.0, 0.6), 1 / 10), 10) for _ in range(size)]


def _sha(text, encoding="utf-8"):
    return hashlib.sha256(text.encode(encoding)).hexdigest()


def _tx_fingerprint(seed, count, start, days):
    pool = build_card_pool(seed)
    lines = [
        f"{t.timestamp.isoformat()}|{t.card.pan}|{t.acceptor!r}|{t.currency}|{t.processing_code}"
        f"|{t.pos_entry_mode}|{t.pos_condition_code}|{t.stan}|{t.rrn}|{t.response_code}"
        f"|{t.auth_code}|{t.amount if t.acceptor.channel is Channel.ATM else '-'}"
        for t in generate_transactions(pool, seed, count, start, days)
    ]
    return _sha("\n".join(lines))


def test_constants_and_exports():
    assert SPEND_SIGMA == 0.6 and isinstance(SPEND_SIGMA, float)
    assert SPEND_CAP == 10.0 and isinstance(SPEND_CAP, float)
    assert "SPEND_SIGMA" in generation.__all__ and "SPEND_CAP" in generation.__all__
    assert (POS_SIGMA, ECOM_SIGMA) == (1.0, 1.2)
    assert (POS_MEDIAN, ECOM_MEDIAN) == (3000, 4500)


def test_card_fields_and_frozen():
    assert [f.name for f in dataclasses.fields(Card)] == ["pan", "issuer", "activity", "spend_factor"]
    card = build_card_pool(1, 5)[0]
    name = "spend_factor"
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(card, name, 2.0)


@pytest.mark.parametrize(
    ("seed", "size", "digest"),
    [
        (42, 3500, "8a18eb33ee9b35c62f2dd1d47e88644ab6bb79e87988c09694c42bab9b238bf7"),
        (7, 50, "928e208f9b6772c627aecc455e60f6df8823d24cea2e912340d5b182b3673798"),
    ],
)
def test_pool_unchanged_except_profile(seed, size, digest):
    pool = build_card_pool(seed, size)
    text = "\n".join(f"{c.pan}|{c.issuer.code}|{c.activity!r}" for c in pool)
    assert _sha(text, "ascii") == digest


@pytest.mark.parametrize(
    ("seed", "size"), [(42, 3500), (0, 100), (-5, 1), (7, 50), (123456, 777), (1, 2)]
)
def test_profile_matches_model(seed, size):
    pool = build_card_pool(seed, size)
    assert [c.spend_factor for c in pool] == _profile_model(seed, size)


def test_profile_caps_reached_with_large_pool():
    factors = [c.spend_factor for c in build_card_pool(3, 100_000)]
    assert min(factors) == 0.1
    assert max(factors) == 10
    assert all(0.1 <= f <= 10 for f in factors)


def test_profile_independent_of_global_random_and_hashseed():
    random.seed(1)
    first = [c.spend_factor for c in build_card_pool(9, 30)]
    random.seed(999)
    assert [c.spend_factor for c in build_card_pool(9, 30)] == first
    code = (
        "from iso8583sim.features.generation import build_card_pool;"
        "print(repr([c.spend_factor for c in build_card_pool(9, 30)]))"
    )
    outs = []
    for value in ("0", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": value}
        run = subprocess.run(
            [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True
        )
        outs.append(run.stdout.strip())
    assert outs[0] == outs[1] == repr(first)


def test_profile_distribution_of_default_pool():
    factors = [c.spend_factor for c in build_card_pool(42)]
    assert len(factors) == 3500
    assert 0.95 <= statistics.median(factors) <= 1.05
    assert 0.57 <= statistics.pstdev([math.log(f) for f in factors]) <= 0.63


@pytest.mark.parametrize(
    ("seed", "count", "start", "days", "digest"),
    [
        (42, 2000, datetime(2026, 3, 1), 7,
         "ee9a235c5cd42d2b310eb41f7094f469c7d7039f3a5f3d26fdaee1bf07b4ea4b"),
        (-7, 500, datetime(2026, 6, 1), 3,
         "4ba7e8987f58b1d7be64cad5ea51f82da0b63f72a0ef39aa72348719353152dc"),
    ],
)
def test_rest_of_transaction_unchanged(seed, count, start, days, digest):
    assert _tx_fingerprint(seed, count, start, days) == digest


def _scaled(pool, factor):
    return tuple(dataclasses.replace(c, spend_factor=c.spend_factor * factor) for c in pool)


def test_amount_follows_own_card_profile_times_two():
    pool = build_card_pool(5, 300)
    base = generate_transactions(pool, 5, 4000, START)
    double = generate_transactions(_scaled(pool, 2), 5, 4000, START)
    checked = 0
    for a, b in zip(base, double, strict=True):
        assert (a.timestamp, a.card.pan, a.acceptor, a.currency, a.stan, a.rrn) == (
            b.timestamp, b.card.pan, b.acceptor, b.currency, b.stan, b.rrn
        )
        assert (a.pos_entry_mode, a.response_code, a.auth_code) == (
            b.pos_entry_mode, b.response_code, b.auth_code
        )
        if a.acceptor.channel is Channel.ATM:
            assert a.amount == b.amount
        elif MIN_AMOUNT < a.amount < MAX_AMOUNT and MIN_AMOUNT < b.amount < MAX_AMOUNT:
            assert abs(b.amount - 2 * a.amount) <= 1
            checked += 1
    assert checked > 2000


def test_changing_one_card_only_changes_its_amounts():
    pool = build_card_pool(6, 200)
    target = pool[3]
    changed = tuple(
        dataclasses.replace(c, spend_factor=c.spend_factor * 3) if c is target else c for c in pool
    )
    base = generate_transactions(pool, 6, 3000, START)
    new = generate_transactions(changed, 6, 3000, START)
    own_diff = 0
    for a, b in zip(base, new, strict=True):
        if a.card.pan != target.pan:
            assert a == b
        else:
            assert dataclasses.replace(a, amount=0, card=target) == dataclasses.replace(
                b, amount=0, card=target
            )
            own_diff += a.amount != b.amount
    assert own_diff > 0


def test_amount_is_lognormal_of_profile_scaled_median():
    """Con el mismo azar, el monto con perfil f es f veces el monto con perfil 1, salvo redondeo y topes."""
    pool = build_card_pool(11, 100)
    txs = generate_transactions(pool, 11, 500, START)
    flat = generate_transactions(
        tuple(dataclasses.replace(c, spend_factor=1.0) for c in pool), 11, 500, START
    )
    for a, b in zip(flat, txs, strict=True):
        if a.acceptor.channel is Channel.ATM:
            continue
        if MIN_AMOUNT < a.amount < MAX_AMOUNT and MIN_AMOUNT < b.amount < MAX_AMOUNT:
            # a = round(exp(mu + s z)), b = round(f exp(mu + s z)): b/a = f salvo redondeo
            assert abs(b.amount - a.amount * b.card.spend_factor) <= 0.5 * b.card.spend_factor + 0.5


def _pan_habit(seed, count=20_000):
    pool = build_card_pool(seed)
    txs = generate_transactions(pool, seed, count, datetime(2026, 3, 2), 7)
    return pool, txs


def _unit(t):
    median = POS_MEDIAN if t.acceptor.channel is Channel.POS else ECOM_MEDIAN
    return median * AMOUNT_SCALE[t.currency]


@pytest.mark.parametrize("seed", [101, 202, 303])
def test_statistics_per_seed(seed):
    _, txs = _pan_habit(seed)
    buy = [t for t in txs if t.acceptor.channel is not Channel.ATM]
    # (1) correlación entre ln(perfil) y mediana de ln(monto/mediana) por PAN
    per_pan = {}
    for t in buy:
        per_pan.setdefault(t.card.pan, (t.card.spend_factor, []))[1].append(
            math.log(t.amount / _unit(t))
        )
    xs, ys = [], []
    for factor, logs in per_pan.values():
        if len(logs) >= 5:
            xs.append(math.log(factor))
            ys.append(statistics.median(logs))
    assert len(xs) > 500
    assert statistics.correlation(xs, ys) >= 0.75
    # (2) dispersión dentro de la tarjeta, sin topes
    for channel, low, high in ((Channel.POS, 0.74, 0.82), (Channel.ECOM, 0.92, 1.10)):
        vals = [
            math.log(t.amount / (_unit(t) * t.card.spend_factor))
            for t in buy
            if t.acceptor.channel is channel and MIN_AMOUNT < t.amount < MAX_AMOUNT
        ]
        assert low <= statistics.pstdev(vals) <= high
    # (3) atípicos normales
    big = sum(t.amount >= 10 * _unit(t) * t.card.spend_factor for t in buy)
    assert big / len(buy) <= 0.01
    # (4) mediana y media por canal y moneda
    for channel, tol in ((Channel.POS, 0.15), (Channel.ECOM, 0.25)):
        for currency in ("840", "484"):
            amounts = [
                t.amount for t in buy if t.acceptor.channel is channel and t.currency == currency
            ]
            nominal = (POS_MEDIAN if channel is Channel.POS else ECOM_MEDIAN) * AMOUNT_SCALE[currency]
            assert abs(statistics.median(amounts) / nominal - 1) <= tol
            assert statistics.fmean(amounts) > 1.3 * statistics.median(amounts)
