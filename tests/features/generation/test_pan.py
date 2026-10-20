"""Pruebas del espacio de PAN sintéticos y del catálogo de emisores."""

import dataclasses

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from iso8583sim.features.generation import (
    ISSUERS,
    MAX_SEQUENCE,
    SYNTHETIC_PREFIX,
    InvalidParameterError,
    Issuer,
    generate_pan,
    is_luhn_valid,
    is_synthetic_pan,
    luhn_check_digit,
)

VECTORS = [
    ("V1", 0, 0, "9999990000000006"),
    ("V2", 0, 1, "9999990000000014"),
    ("V3", 1, 1234567, "9999990112345679"),
    ("V4", 2, 5000000, "9999990250000003"),
    ("V5", 3, 9999999, "9999990399999990"),
]


# a. Catálogo


def test_catalog_matches_spec_table():
    assert ISSUERS == (
        Issuer("00", "840", "debit", "alpha"),
        Issuer("01", "840", "credit", "beta"),
        Issuer("02", "484", "debit", "alpha"),
        Issuer("03", "484", "credit", "beta"),
    )


def test_catalog_prefixes_unique_eight_digits_synthetic():
    prefixes = [issuer.prefix for issuer in ISSUERS]
    assert len(set(prefixes)) == len(prefixes)
    for prefix in prefixes:
        assert len(prefix) == 8
        assert prefix.isascii() and prefix.isdigit()
        assert prefix.startswith("999999")
    assert SYNTHETIC_PREFIX == "999999"


def test_issuer_is_immutable():
    with pytest.raises(dataclasses.FrozenInstanceError):
        ISSUERS[0].code = "09"  # type: ignore[misc]


# b. Vectores


@pytest.mark.parametrize(("vector_id", "index", "sequence", "expected"), VECTORS)
def test_generation_vectors(vector_id, index, sequence, expected):
    pan = generate_pan(ISSUERS[index], sequence)
    assert pan == expected, vector_id
    assert luhn_check_digit(expected[:-1]) == expected[-1]
    assert is_luhn_valid(expected)
    assert is_synthetic_pan(expected)


@pytest.mark.parametrize(
    ("pan", "expected"),
    [
        ("4111111111111111", True),
        ("4111111111111112", False),
        ("79927398713", True),
    ],
)
def test_public_luhn_vectors(pan, expected):
    assert is_luhn_valid(pan) is expected


# c. Sustitución exhaustiva


def test_every_single_digit_substitution_of_v3_is_rejected():
    original = "9999990112345679"
    count = 0
    for position in range(16):
        for digit in "0123456789":
            if digit == original[position]:
                continue
            mutated = original[:position] + digit + original[position + 1 :]
            count += 1
            assert not is_luhn_valid(mutated), mutated
            assert not is_synthetic_pan(mutated), mutated
    assert count == 144


# d. Parámetros inválidos


@pytest.mark.parametrize("sequence", [-1, 10_000_000, 1.0, "1", None, True, False])
def test_generate_pan_rejects_invalid_sequence(sequence):
    with pytest.raises(InvalidParameterError) as info:
        generate_pan(ISSUERS[0], sequence)  # type: ignore[arg-type]
    assert info.value.parameter == "sequence"


@pytest.mark.parametrize(
    "issuer",
    [
        Issuer("04", "840", "debit", "alpha"),
        Issuer("00", "484", "debit", "alpha"),
    ],
    ids=["foreign_issuer", "altered_issuer"],
)
def test_generate_pan_rejects_invalid_issuer(issuer):
    with pytest.raises(InvalidParameterError) as info:
        generate_pan(issuer, 1)
    assert info.value.parameter == "issuer"


@pytest.mark.parametrize("body", ["", "12a", "\u0663\u0663", "\u00b2", " 12", None, 123])
def test_luhn_check_digit_rejects_invalid_body(body):
    with pytest.raises(InvalidParameterError) as info:
        luhn_check_digit(body)  # type: ignore[arg-type]
    assert info.value.parameter == "body"


def test_invalid_parameter_error_is_value_error():
    assert issubclass(InvalidParameterError, ValueError)


# e. is_luhn_valid falso


@pytest.mark.parametrize(
    "value",
    ["", "1", "abc", "\u0663\u0663", "4111 1111 1111 1111", None, 123],
)
def test_is_luhn_valid_false(value):
    assert is_luhn_valid(value) is False  # type: ignore[arg-type]


# f. is_synthetic_pan falso


@pytest.mark.parametrize(
    "pan",
    [
        pytest.param("999999011234567", id="15_digits"),
        pytest.param("99999901123456790", id="17_digits"),
        pytest.param("4111111111111111", id="other_prefix_luhn_valid"),
        pytest.param("9999980112345679", id="prefix_999998"),
        pytest.param("9999990412345676", id="issuer_04_not_in_catalog_luhn_valid"),
        pytest.param("9999990112345670", id="luhn_invalid"),
        pytest.param("999999001234562", id="15_digits_prefix_issuer_and_luhn_valid"),
        pytest.param("99999900123456788", id="17_digits_prefix_issuer_and_luhn_valid"),
        pytest.param("", id="empty"),
        pytest.param("99999901123456\u0669\u0669", id="non_ascii_digits"),
        pytest.param("999999011234567a", id="letter"),
    ],
)
def test_is_synthetic_pan_false(pan):
    assert is_synthetic_pan(pan) is False


def test_is_synthetic_pan_false_for_non_str():
    assert is_synthetic_pan(None) is False  # type: ignore[arg-type]
    assert is_synthetic_pan(9999990112345679) is False  # type: ignore[arg-type]


# g. Límites


@pytest.mark.parametrize("issuer", ISSUERS)
@pytest.mark.parametrize("sequence", [0, MAX_SEQUENCE])
def test_boundaries(issuer, sequence):
    pan = generate_pan(issuer, sequence)
    assert len(pan) == 16
    assert pan.startswith(issuer.prefix)
    assert pan[8:15] == f"{sequence:07d}"
    assert is_synthetic_pan(pan)


# h. Propiedad


@settings(max_examples=300)
@given(
    issuer=st.sampled_from(ISSUERS),
    sequence=st.integers(min_value=0, max_value=MAX_SEQUENCE),
)
def test_property_generated_pan_is_synthetic(issuer, sequence):
    pan = generate_pan(issuer, sequence)
    assert is_synthetic_pan(pan)
    assert len(pan) == 16
    assert pan.startswith(issuer.prefix)
    assert int(pan[8:15]) == sequence


@settings(max_examples=300)
@given(
    first=st.tuples(st.sampled_from(ISSUERS), st.integers(0, MAX_SEQUENCE)),
    second=st.tuples(st.sampled_from(ISSUERS), st.integers(0, MAX_SEQUENCE)),
)
def test_property_distinct_pairs_give_distinct_pans(first, second):
    if first != second:
        assert generate_pan(*first) != generate_pan(*second)
