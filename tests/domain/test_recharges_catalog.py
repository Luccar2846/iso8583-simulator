"""Pruebas del catálogo, la tabla de códigos y la validación de la operación (spec 033)."""

import dataclasses
from collections.abc import Callable

import pytest

from iso8583sim.domain.recharges import (
    MAX_OPERATION_AMOUNT,
    NEUTRAL_CODES,
    Catalog,
    Cause,
    Operation,
    OperationKind,
    Package,
    Platform,
    Subscriber,
    response_codes,
)
from iso8583sim.features.generation import InvalidParameterError

NAMES = [
    "APPROVED",
    "PLATFORM_UNAVAILABLE",
    "DATABASE_UNAVAILABLE",
    "INVALID_DATETIME",
    "MERCHANT_BLOCKED",
    "INVALID_DN",
    "INVALID_PACKAGE",
    "INVALID_AMOUNT",
    "INSUFFICIENT_BALANCE",
    "REVERSAL_MISMATCH",
    "ALREADY_REVERSED",
]
GOOD = dict(NEUTRAL_CODES)


def call(function: Callable[..., object], *args: object) -> object:
    """Llama con argumentos de tipo equivocado a propósito, sin ocultar nada al verificador de tipos."""
    return function(*args)


def sub(dn: object, balance: object) -> Subscriber:
    return dataclasses.replace(Subscriber("1", 1), dn=dn, balance=balance)


def pack(code: object, price: object) -> Package:
    return dataclasses.replace(Package("P", 1), code=code, price=price)


def catalog(**changes: object) -> Catalog:
    base = Catalog(
        subscribers=(Subscriber("0000000001", 100),),
        packages=(Package("P1", 50),),
        recharge_amounts=(10, 20),
        blocked_merchants=("BAD",),
    )
    return dataclasses.replace(base, **changes)


def operation(**changes: object) -> Operation:
    base = Operation(
        kind=OperationKind.RECHARGE,
        dn="0000000001",
        amount=10,
        merchant="M1",
        package=None,
        transmitted_at="0102030405",
        local_time="030405",
        local_date="0102",
        trace="000001",
    )
    return dataclasses.replace(base, **changes)


def test_cause_members_values_and_order() -> None:
    assert [c.name for c in Cause] == NAMES
    assert all(c.value == c.name.lower() for c in Cause)
    assert [o.value for o in OperationKind] == ["recharge", "package"]


def test_neutral_codes_table() -> None:
    assert [c for c, _ in NEUTRAL_CODES] == list(Cause)
    assert [v for _, v in NEUTRAL_CODES] == ["00", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "RA"]
    assert MAX_OPERATION_AMOUNT == 999_999_999_999


def test_dataclasses_are_frozen_with_ordered_fields() -> None:
    assert [f.name for f in dataclasses.fields(Subscriber)] == ["dn", "balance"]
    assert [f.name for f in dataclasses.fields(Package)] == ["code", "price"]
    assert [f.name for f in dataclasses.fields(Catalog)] == [
        "subscribers",
        "packages",
        "recharge_amounts",
        "blocked_merchants",
    ]
    assert [f.name for f in dataclasses.fields(Operation)] == [
        "kind",
        "dn",
        "amount",
        "merchant",
        "package",
        "transmitted_at",
        "local_time",
        "local_date",
        "trace",
    ]
    samples = (Subscriber("1", 1), Package("P", 1), catalog(), operation())
    for sample in samples:
        field = dataclasses.fields(sample)[0].name
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(sample, field, None)


def fails(codes: object, message: str) -> None:
    with pytest.raises(InvalidParameterError) as info:
        call(response_codes, codes)
    assert info.value.parameter == "codes"
    assert str(info.value) == message


def test_response_codes_accepts_and_copies() -> None:
    original = dict(GOOD)
    result = response_codes(original)
    assert result == GOOD
    original[Cause.INVALID_DN] = "ZZ"
    assert result == GOOD
    assert result is not original


def test_response_codes_accepts_letters_and_digits() -> None:
    codes = dict(GOOD)
    codes[Cause.INVALID_DN] = "aZ"
    codes[Cause.INVALID_PACKAGE] = "09"
    assert response_codes(codes) == codes


STRUCT = "codes debe ser un dict con exactamente una entrada por causa"


def test_response_codes_row1_structure() -> None:
    fails(list(GOOD.items()), STRUCT)
    missing = dict(GOOD)
    del missing[Cause.ALREADY_REVERSED]
    fails(missing, STRUCT)
    extra: dict[object, str] = dict(GOOD)
    extra["otra"] = "ZZ"
    fails(extra, STRUCT)
    wrong_key: dict[object, str] = dict(GOOD)
    del wrong_key[Cause.ALREADY_REVERSED]
    wrong_key["already_reversed"] = "RA"
    fails(wrong_key, STRUCT)


@pytest.mark.parametrize("bad", ["", "R", "R12", "é1", "1 ", "a-", 12, None, b"R1", "٣٣", "ＲＡ"])
def test_response_codes_row2_format(bad: object) -> None:
    codes: dict[Cause, object] = dict(GOOD)
    codes[Cause.INVALID_DN] = bad
    fails(codes, "el código de invalid_dn debe tener 2 letras o dígitos ASCII")


def test_response_codes_row2_reports_first_failing_cause_in_order() -> None:
    codes: dict[Cause, object] = dict(GOOD)
    codes[Cause.ALREADY_REVERSED] = "x"
    codes[Cause.INVALID_PACKAGE] = "x"
    fails(codes, "el código de invalid_package debe tener 2 letras o dígitos ASCII")


def test_response_codes_row2_wins_over_row3_and_row4() -> None:
    codes: dict[Cause, object] = dict(GOOD)
    codes[Cause.APPROVED] = "0"
    codes[Cause.INVALID_DN] = "R1"
    fails(codes, "el código de approved debe tener 2 letras o dígitos ASCII")


def test_response_codes_row3_approved_must_be_00() -> None:
    codes = dict(GOOD)
    codes[Cause.APPROVED] = "AA"
    fails(codes, "el código de approved debe ser 00")
    codes[Cause.INVALID_DN] = "AA"  # también repetido: gana la fila 3
    fails(codes, "el código de approved debe ser 00")


def test_response_codes_row4_duplicates() -> None:
    codes = dict(GOOD)
    codes[Cause.ALREADY_REVERSED] = "R1"
    fails(codes, "dos causas no pueden tener el mismo código")
    codes = dict(GOOD)
    codes[Cause.INVALID_DN] = "00"
    fails(codes, "dos causas no pueden tener el mismo código")


def test_response_codes_messages_hide_values() -> None:
    codes: dict[Cause, object] = dict(GOOD)
    codes[Cause.INVALID_DN] = "SECRETO"
    with pytest.raises(InvalidParameterError) as info:
        call(response_codes, codes)
    assert "SECRETO" not in str(info.value)


def bad_catalog(parameter: str, **changes: object) -> None:
    with pytest.raises(InvalidParameterError) as info:
        Platform(catalog(**changes))
    assert info.value.parameter == parameter
    assert str(info.value) == f"{parameter} no es válido en el catálogo"


def test_platform_row1_not_a_catalog() -> None:
    for value in (None, {}, "x"):
        with pytest.raises(InvalidParameterError) as info:
            call(Platform, value)
        assert info.value.parameter == "catalog"
        assert str(info.value) == "catalog debe ser un Catalog"


def test_platform_accepts_empty_and_repeated_values() -> None:
    Platform(Catalog((), (), (), ()))
    Platform(catalog(recharge_amounts=(10, 10), blocked_merchants=("A", "A")))
    Platform(catalog(subscribers=(Subscriber("9" * 19, 0),)))
    Platform(catalog(packages=(Package("P", 1), Package("Q", MAX_OPERATION_AMOUNT))))


@pytest.mark.parametrize(
    "value",
    [
        [Subscriber("1", 1)],
        (Subscriber("1", 1), object()),
        (Subscriber("", 1),),
        (Subscriber("9" * 20, 1),),
        (Subscriber("12a", 1),),
        (Subscriber("１２", 1),),
        (Subscriber("²", 1),),
        (sub(1, 1),),
        (Subscriber("1", -1),),
        (Subscriber("1", True),),
        (sub("1", 1.0),),
        (Subscriber("1", 1), Subscriber("1", 2)),
    ],
)
def test_platform_row2_subscribers(value: object) -> None:
    bad_catalog("subscribers", subscribers=value)


@pytest.mark.parametrize(
    "value",
    [
        [Package("P", 1)],
        (Package("P", 1), 3),
        (Package("", 1),),
        (pack(1, 1),),
        (Package("P", 0),),
        (Package("P", MAX_OPERATION_AMOUNT + 1),),
        (Package("P", True),),
        (pack("P", 1.0),),
        (Package("P", 1), Package("P", 2)),
    ],
)
def test_platform_row3_packages(value: object) -> None:
    bad_catalog("packages", packages=value)


@pytest.mark.parametrize(
    "value", [[10], (0,), (-1,), (MAX_OPERATION_AMOUNT + 1,), (True,), (1.0,), ("10",), (10, None)]
)
def test_platform_row4_recharge_amounts(value: object) -> None:
    bad_catalog("recharge_amounts", recharge_amounts=value)


@pytest.mark.parametrize("value", [["A"], ("",), (1,), ("A", None), (b"A",)])
def test_platform_row5_blocked_merchants(value: object) -> None:
    bad_catalog("blocked_merchants", blocked_merchants=value)


def test_platform_validation_order() -> None:
    both = dict(subscribers=[], packages=[], recharge_amounts=[], blocked_merchants=[])
    for first, rest in (
        ("subscribers", ("packages", "recharge_amounts", "blocked_merchants")),
        ("packages", ("recharge_amounts", "blocked_merchants")),
        ("recharge_amounts", ("blocked_merchants",)),
    ):
        changes = {k: v for k, v in both.items() if k == first or k in rest}
        bad_catalog(first, **changes)


def test_platform_messages_hide_values() -> None:
    with pytest.raises(InvalidParameterError) as info:
        Platform(catalog(subscribers=(Subscriber("12345678901234567890", 1),)))
    assert "1234567890" not in str(info.value)


def process_fails(parameter: str, message: str, op: object, fault: object = None) -> None:
    platform = Platform(catalog())
    with pytest.raises(InvalidParameterError) as info:
        call(platform.process, op, fault)
    assert info.value.parameter == parameter
    assert str(info.value) == message
    assert platform.balance("0000000001") == 100


def test_process_row1_not_an_operation() -> None:
    for value in (None, "x", {"kind": 1}):
        process_fails("operation", "operation debe ser una Operation", value)


BAD_FIELDS = [
    ("kind", "recharge"),
    ("kind", None),
    ("dn", 1),
    ("dn", None),
    ("amount", True),
    ("amount", 1.0),
    ("amount", "1"),
    ("amount", -1),
    ("amount", MAX_OPERATION_AMOUNT + 1),
    ("merchant", None),
    ("merchant", 5),
    ("package", 5),
    ("package", b"P1"),
    ("transmitted_at", 102030405),
    ("transmitted_at", None),
    ("local_time", 30405),
    ("local_time", None),
    ("local_date", 102),
    ("local_date", None),
]


@pytest.mark.parametrize(("field", "value"), BAD_FIELDS)
def test_process_rows_2_to_9_each_field(field: str, value: object) -> None:
    process_fails(field, f"{field} no es válido en la operación", operation(**{field: value}))


def test_process_field_boundaries_are_valid_values() -> None:
    platform = Platform(catalog(recharge_amounts=(MAX_OPERATION_AMOUNT,)))
    assert platform.process(operation(amount=0)) is Cause.INVALID_AMOUNT
    assert platform.process(operation(amount=MAX_OPERATION_AMOUNT)) is Cause.APPROVED
    assert platform.process(operation(package=None)) is Cause.INVALID_AMOUNT
    assert platform.process(operation(merchant="")) is Cause.INVALID_AMOUNT


def test_process_field_validation_follows_class_order() -> None:
    order = ["kind", "dn", "amount", "merchant", "package", "transmitted_at", "local_time", "local_date"]
    bad = dict(BAD_FIELDS[i] for i in (0, 2, 4, 9, 11, 13, 15, 17))
    for i, first in enumerate(order):
        changes = {name: bad[name] for name in order[i:]}
        process_fails(first, f"{first} no es válido en la operación", operation(**changes))


@pytest.mark.parametrize("fault", [Cause.APPROVED, Cause.INVALID_DN, "platform_unavailable", True, 1])
def test_process_row10_fault(fault: object) -> None:
    process_fails("fault", "fault debe ser platform_unavailable o database_unavailable", operation(), fault)


def test_process_field_error_wins_over_fault_error() -> None:
    process_fails("amount", "amount no es válido en la operación", operation(amount=True), "x")


def test_process_messages_hide_values() -> None:
    platform = Platform(catalog())
    with pytest.raises(InvalidParameterError) as info:
        call(platform.process, operation(dn=1234567))
    assert "1234567" not in str(info.value)
    with pytest.raises(InvalidParameterError) as info:
        call(platform.process, operation(amount="987654"))
    assert "987654" not in str(info.value)


def test_balance_and_key_error() -> None:
    platform = Platform(catalog())
    assert platform.balance("0000000001") == 100
    with pytest.raises(KeyError):
        platform.balance("0000000002")
