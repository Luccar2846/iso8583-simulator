"""Pruebas del pool de tarjetas sintéticas."""

import dataclasses
import hashlib
import os
import random
import statistics
import subprocess
import sys
from collections import Counter

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from iso8583sim.features.generation import (
    ACTIVITY_CAP,
    DEFAULT_POOL_SIZE,
    ISSUER_WEIGHTS,
    ISSUERS,
    MAX_POOL_SIZE,
    Card,
    InvalidParameterError,
    build_card_pool,
    is_synthetic_pan,
)

WEIGHTS = {"00": 35, "01": 25, "02": 25, "03": 15}


def _digest(pool):
    text = ";".join(f"{card.pan}:{card.activity!r}" for card in pool)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


# a. Forma


def test_constants_match_spec():
    assert DEFAULT_POOL_SIZE == 3500
    assert MAX_POOL_SIZE == 100_000
    assert ACTIVITY_CAP == 100.0
    assert ISSUER_WEIGHTS == (("00", 35), ("01", 25), ("02", 25), ("03", 15))


def test_pool_shape():
    pool = build_card_pool(42)
    assert isinstance(pool, tuple)
    assert len(pool) == 3500
    assert all(isinstance(card, Card) for card in pool)
    assert len({card.pan for card in pool}) == 3500
    for card in pool:
        assert is_synthetic_pan(card.pan)
        assert card.issuer in ISSUERS
        assert card.pan.startswith(card.issuer.prefix)


def test_card_is_immutable():
    card = build_card_pool(42, 1)[0]
    with pytest.raises(dataclasses.FrozenInstanceError):
        card.pan = "0"  # type: ignore[misc]


# b. Cuotas


def test_exact_quotas_at_default_size():
    counts = Counter(card.issuer.code for card in build_card_pool(42))
    assert counts == {"00": 1225, "01": 875, "02": 875, "03": 525}


@pytest.mark.parametrize("size", [1, 2, 7, 99, 100, 1001, 3501])
def test_quotas_within_one_of_ideal(size):
    counts = Counter(card.issuer.code for card in build_card_pool(42, size))
    assert sum(counts.values()) == size
    for code, weight in WEIGHTS.items():
        assert abs(counts[code] - size * weight / 100) < 1, (size, code)


# c. Determinismo


def test_same_seed_same_pool():
    assert build_card_pool(7, 500) == build_card_pool(7, 500)


def test_different_seeds_differ():
    first = build_card_pool(1, 500)
    second = build_card_pool(2, 500)
    assert {c.pan for c in first} != {c.pan for c in second}
    assert [c.activity for c in first] != [c.activity for c in second]


def test_global_random_state_does_not_matter():
    random.seed(1)
    first = build_card_pool(42, 300)
    random.seed(2)
    second = build_card_pool(42, 300)
    assert first == second


def test_pool_identical_across_hash_seeds():
    code = (
        "import hashlib\n"
        "from iso8583sim.features.generation import build_card_pool\n"
        "pool = build_card_pool(42)\n"
        "text = ';'.join(f'{c.pan}:{c.activity!r}' for c in pool)\n"
        "print(hashlib.sha256(text.encode('ascii')).hexdigest())\n"
    )
    digests = set()
    for hash_seed in ("0", "12345"):
        env = dict(os.environ, PYTHONHASHSEED=hash_seed)
        result = subprocess.run(
            [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True
        )
        digests.add(result.stdout.strip())
    digests.add(_digest(build_card_pool(42)))
    assert len(digests) == 1


# d. Secuencias no consecutivas


def test_sequences_are_sparse_not_consecutive():
    pool = build_card_pool(42)
    sequences = sorted(int(c.pan[8:15]) for c in pool if c.issuer.code == "00")
    assert len(sequences) == 1225
    assert sequences[-1] - sequences[0] > 1_000_000
    assert sequences != list(range(sequences[0], sequences[0] + len(sequences)))


# e. Actividad sesgada


def test_activity_is_skewed_and_capped():
    activities = [card.activity for card in build_card_pool(42)]
    assert min(activities) >= 1.0
    assert max(activities) <= ACTIVITY_CAP
    assert statistics.mean(activities) > statistics.median(activities)
    assert max(activities) >= 10 * min(activities)
    ordered = sorted(activities, reverse=True)
    share = sum(ordered[: len(ordered) // 10]) / sum(ordered)
    assert 0.25 < share < 0.65


# f. Parámetros inválidos


@pytest.mark.parametrize("size", [0, -1, 100_001, True, False, 1.0, "1", None])
def test_invalid_size(size):
    with pytest.raises(InvalidParameterError) as info:
        build_card_pool(42, size)  # type: ignore[arg-type]
    assert info.value.parameter == "size"


@pytest.mark.parametrize("seed", [1.0, "1", None, True, False])
def test_invalid_seed(seed):
    with pytest.raises(InvalidParameterError) as info:
        build_card_pool(seed, 10)  # type: ignore[arg-type]
    assert info.value.parameter == "seed"


def test_seed_is_validated_before_size():
    with pytest.raises(InvalidParameterError) as info:
        build_card_pool(1.0, 0)  # type: ignore[arg-type]
    assert info.value.parameter == "seed"


@pytest.mark.parametrize("seed", [0, -5, 2**63, -(2**63)])
def test_valid_seeds(seed):
    assert len(build_card_pool(seed, 10)) == 10


@pytest.mark.parametrize("size", [1, MAX_POOL_SIZE])
def test_valid_size_bounds(size):
    assert len(build_card_pool(3, size)) == size


# g. Propiedad


@settings(max_examples=100, deadline=None)
@given(
    seed=st.integers(min_value=-(2**63), max_value=2**63 - 1),
    size=st.integers(min_value=1, max_value=200),
)
def test_property_pool_invariants(seed, size):
    pool = build_card_pool(seed, size)
    assert len(pool) == size
    assert len({card.pan for card in pool}) == size
    for card in pool:
        assert is_synthetic_pan(card.pan)
        assert 1.0 <= card.activity <= ACTIVITY_CAP
