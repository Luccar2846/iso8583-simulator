"""Reglas de la compra de recargas y paquetes: orden, límites, calendario y saldo (spec 033)."""

import dataclasses
import random

import pytest

from iso8583sim.domain.recharges import (
    MAX_OPERATION_AMOUNT,
    Catalog,
    Cause,
    Operation,
    OperationKind,
    Package,
    Platform,
    Subscriber,
)

DN = "0000000001"
OTHER = "0000000002"
PACKAGE = OperationKind.PACKAGE
RECHARGE = OperationKind.RECHARGE


def make_catalog(**changes: object) -> Catalog:
    base = Catalog(
        subscribers=(Subscriber(DN, 100), Subscriber(OTHER, 0)),
        packages=(Package("P1", 50), Package("P2", 100), Package("P3", 150)),
        recharge_amounts=(50, 100, 500),
        blocked_merchants=("BAD",),
    )
    return dataclasses.replace(base, **changes)


def op(**changes: object) -> Operation:
    base = Operation(
        kind=RECHARGE,
        dn=DN,
        amount=100,
        merchant="M1",
        package=None,
        transmitted_at="0102030405",
        local_time="030405",
        local_date="0102",
        trace="000001",
    )
    return dataclasses.replace(base, **changes)


def pkg(**changes: object) -> Operation:
    values: dict[str, object] = {"kind": PACKAGE, "package": "P1", "amount": 50}
    values.update(changes)
    return op(**values)


def platform() -> Platform:
    return Platform(make_catalog())


def test_valid_recharge_and_package_are_approved() -> None:
    p = platform()
    assert p.process(op()) is Cause.APPROVED
    assert p.process(pkg()) is Cause.APPROVED


def test_approved_recharge_adds_and_package_subtracts() -> None:
    p = platform()
    p.process(op(amount=500))
    assert p.balance(DN) == 600
    p.process(pkg(package="P2", amount=100))
    assert p.balance(DN) == 500
    assert p.balance(OTHER) == 0


def test_recharge_has_no_upper_limit_on_balance() -> None:
    p = Platform(make_catalog(recharge_amounts=(MAX_OPERATION_AMOUNT,)))
    p.process(op(amount=MAX_OPERATION_AMOUNT))
    p.process(op(amount=MAX_OPERATION_AMOUNT))
    assert p.balance(DN) == 100 + 2 * MAX_OPERATION_AMOUNT


def test_faults_win_over_everything_and_keep_balance() -> None:
    p = platform()
    broken = op(transmitted_at="1302030405", merchant="BAD", dn="9", amount=0)
    assert p.process(broken, Cause.PLATFORM_UNAVAILABLE) is Cause.PLATFORM_UNAVAILABLE
    assert p.process(broken, Cause.DATABASE_UNAVAILABLE) is Cause.DATABASE_UNAVAILABLE
    assert p.process(op(), Cause.PLATFORM_UNAVAILABLE) is Cause.PLATFORM_UNAVAILABLE
    assert p.process(pkg(), Cause.DATABASE_UNAVAILABLE) is Cause.DATABASE_UNAVAILABLE
    assert p.balance(DN) == 100


# Calendario ----------------------------------------------------------------------------------

BAD_DATES = ["0001", "0100", "1301", "0132", "0230", "0431", "0631", "0931", "1131", "0229x", "00", "", "010", "01022"]
GOOD_DATES = ["0101", "0131", "0229", "0228", "0331", "0430", "0630", "0930", "1130", "1231", "0731", "0831", "1031", "0531"]


@pytest.mark.parametrize("date", GOOD_DATES)
def test_valid_local_dates(date: str) -> None:
    assert platform().process(op(local_date=date)) is Cause.APPROVED


@pytest.mark.parametrize("date", BAD_DATES)
def test_invalid_local_dates(date: str) -> None:
    assert platform().process(op(local_date=date)) is Cause.INVALID_DATETIME


@pytest.mark.parametrize("date", GOOD_DATES)
def test_valid_transmission_dates(date: str) -> None:
    assert platform().process(op(transmitted_at=date + "030405")) is Cause.APPROVED


@pytest.mark.parametrize("date", [d for d in BAD_DATES if len(d) == 4])
def test_invalid_transmission_dates(date: str) -> None:
    assert platform().process(op(transmitted_at=date + "030405")) is Cause.INVALID_DATETIME


GOOD_TIMES = ["000000", "235959", "120000", "005959", "230000", "010101"]
BAD_TIMES = ["240000", "006000", "000060", "246060", "995959", "235960", "236000", "00000", "0000000", "", "12a456"]


@pytest.mark.parametrize("time", GOOD_TIMES)
def test_valid_times(time: str) -> None:
    assert platform().process(op(local_time=time)) is Cause.APPROVED
    assert platform().process(op(transmitted_at="0102" + time)) is Cause.APPROVED


@pytest.mark.parametrize("time", BAD_TIMES)
def test_invalid_times(time: str) -> None:
    assert platform().process(op(local_time=time)) is Cause.INVALID_DATETIME
    if len(time) == 6:
        assert platform().process(op(transmitted_at="0102" + time)) is Cause.INVALID_DATETIME


@pytest.mark.parametrize(
    "text",
    ["010203040", "01020304050", "", "0102030405 ", "01020304５5", "01020³0405", "-102030405", "+102030405"],
)
def test_transmitted_at_needs_exactly_ten_ascii_digits(text: str) -> None:
    assert platform().process(op(transmitted_at=text)) is Cause.INVALID_DATETIME


@pytest.mark.parametrize(
    ("field", "text"),
    [
        ("local_time", "03040"),
        ("local_time", "0304055"),
        ("local_time", "03０405"),
        ("local_date", "010"),
        ("local_date", "01022"),
        ("local_date", "０１０２"),
        ("local_date", "+102"),
        ("local_time", "+30405"),
    ],
)
def test_short_or_non_ascii_time_fields(field: str, text: str) -> None:
    assert platform().process(op(**{field: text})) is Cause.INVALID_DATETIME


def test_one_missing_digit_that_still_reads_is_invalid() -> None:
    # «010203045» tiene 9 dígitos y se podría leer como fecha y hora válidas.
    assert platform().process(op(transmitted_at="010203045")) is Cause.INVALID_DATETIME
    assert platform().process(op(local_time="03045")) is Cause.INVALID_DATETIME
    assert platform().process(op(local_date="102")) is Cause.INVALID_DATETIME


def test_three_time_fields_are_independent() -> None:
    p = platform()
    assert p.process(op(transmitted_at="0102030405", local_time="030405", local_date="0301")) is Cause.APPROVED
    assert p.process(op(transmitted_at="1231235959", local_time="000000", local_date="0101")) is Cause.APPROVED
    assert p.process(op(transmitted_at="0102030405", local_time="240000")) is Cause.INVALID_DATETIME
    assert p.process(op(transmitted_at="0102030405", local_date="1301")) is Cause.INVALID_DATETIME
    assert p.process(op(transmitted_at="1302030405")) is Cause.INVALID_DATETIME


# Orden y una regla a la vez -------------------------------------------------------------------


def test_each_rule_alone() -> None:
    p = platform()
    assert p.process(op(local_date="1301")) is Cause.INVALID_DATETIME
    assert p.process(op(merchant="BAD")) is Cause.MERCHANT_BLOCKED
    assert p.process(op(dn="0000000009")) is Cause.INVALID_DN
    assert p.process(pkg(package="PX")) is Cause.INVALID_PACKAGE
    assert p.process(pkg(package=None)) is Cause.INVALID_PACKAGE
    assert p.process(pkg(amount=49)) is Cause.INVALID_AMOUNT
    assert p.process(op(amount=75)) is Cause.INVALID_AMOUNT
    assert p.process(pkg(package="P3", amount=150)) is Cause.INSUFFICIENT_BALANCE


def test_adjacent_rules_each_pair() -> None:
    p = platform()
    both = [
        (pkg(transmitted_at="1302030405", merchant="BAD"), Cause.INVALID_DATETIME),
        (pkg(merchant="BAD", dn="0000000009"), Cause.MERCHANT_BLOCKED),
        (pkg(dn="0000000009", package="PX"), Cause.INVALID_DN),
        (pkg(package="PX", amount=49), Cause.INVALID_PACKAGE),
        (pkg(package="P3", amount=200), Cause.INVALID_AMOUNT),
        (pkg(transmitted_at="1302030405", package="PX", amount=1), Cause.INVALID_DATETIME),
        (pkg(merchant="BAD", package="P3", amount=1), Cause.MERCHANT_BLOCKED),
    ]
    for operation, cause in both:
        assert p.process(operation) is cause
    assert p.balance(DN) == 100


def test_unknown_dn_with_amount_over_balance_is_invalid_dn() -> None:
    assert platform().process(pkg(dn="0000000009", package="P3", amount=150)) is Cause.INVALID_DN


# Límites -------------------------------------------------------------------------------------


def test_exact_balance_is_approved_and_one_more_is_not() -> None:
    p = platform()
    assert p.process(pkg(package="P2", amount=100)) is Cause.APPROVED
    assert p.balance(DN) == 0
    p = Platform(make_catalog(subscribers=(Subscriber(DN, 149),)))
    assert p.process(pkg(package="P3", amount=150)) is Cause.INSUFFICIENT_BALANCE
    assert p.balance(DN) == 149
    p = Platform(make_catalog(subscribers=(Subscriber(DN, 150),)))
    assert p.process(pkg(package="P3", amount=150)) is Cause.APPROVED
    assert p.balance(DN) == 0


def test_recharge_ignores_balance() -> None:
    p = platform()
    assert p.process(op(dn=OTHER, amount=50)) is Cause.APPROVED
    assert p.balance(OTHER) == 50


def test_zero_balance_buys_nothing() -> None:
    assert platform().process(pkg(dn=OTHER)) is Cause.INSUFFICIENT_BALANCE


def test_package_needs_its_exact_price() -> None:
    p = platform()
    assert p.process(pkg(amount=51)) is Cause.INVALID_AMOUNT
    assert p.process(pkg(amount=49)) is Cause.INVALID_AMOUNT
    assert p.process(pkg(amount=0)) is Cause.INVALID_AMOUNT
    assert p.process(pkg(package="P1", amount=100)) is Cause.INVALID_AMOUNT
    assert p.balance(DN) == 100


def test_package_does_not_accept_a_recharge_amount() -> None:
    # 500 es un monto de recarga admitido, pero no el precio de P1.
    assert platform().process(pkg(amount=500)) is Cause.INVALID_AMOUNT


def test_recharge_does_not_accept_a_package_price() -> None:
    # 150 es el precio de P3 pero no un monto de recarga.
    assert platform().process(op(amount=150)) is Cause.INVALID_AMOUNT


def test_recharge_needs_a_listed_amount() -> None:
    p = platform()
    for amount in (0, 49, 51, 99, 101, 499, 501, MAX_OPERATION_AMOUNT):
        assert p.process(op(amount=amount)) is Cause.INVALID_AMOUNT
    assert p.balance(DN) == 100


def test_recharge_ignores_package_even_unknown() -> None:
    p = platform()
    assert p.process(op(package="NO-EXISTE")) is Cause.APPROVED
    assert p.process(op(package="P1", amount=100)) is Cause.APPROVED


def test_unknown_merchant_is_accepted_and_blocked_one_is_rejected() -> None:
    p = Platform(make_catalog(blocked_merchants=("A", "B")))
    assert p.process(op(merchant="C")) is Cause.APPROVED
    assert p.process(op(merchant="A")) is Cause.MERCHANT_BLOCKED
    assert p.process(op(merchant="B")) is Cause.MERCHANT_BLOCKED
    assert p.process(op(merchant="a")) is Cause.APPROVED
    assert p.process(op(merchant="")) is Cause.APPROVED


def test_empty_catalog_rejects_everything_by_dn() -> None:
    p = Platform(Catalog((), (), (), ()))
    assert p.process(op()) is Cause.INVALID_DN
    assert p.process(pkg()) is Cause.INVALID_DN


def test_dn_of_nineteen_digits() -> None:
    dn = "9" * 19
    p = Platform(make_catalog(subscribers=(Subscriber(dn, 5),)))
    assert p.process(op(dn=dn, amount=50)) is Cause.APPROVED
    assert p.process(op(dn="9" * 20, amount=50)) is Cause.INVALID_DN
    assert p.process(op(dn="9" * 18, amount=50)) is Cause.INVALID_DN
    assert p.balance(dn) == 55


def test_package_price_one_and_maximum() -> None:
    p = Platform(
        make_catalog(
            subscribers=(Subscriber(DN, MAX_OPERATION_AMOUNT),),
            packages=(Package("LOW", 1), Package("HIGH", MAX_OPERATION_AMOUNT)),
        )
    )
    assert p.process(pkg(package="LOW", amount=1)) is Cause.APPROVED
    assert p.process(pkg(package="HIGH", amount=MAX_OPERATION_AMOUNT)) is Cause.INSUFFICIENT_BALANCE
    assert p.process(pkg(package="LOW", amount=0)) is Cause.INVALID_AMOUNT
    assert p.balance(DN) == MAX_OPERATION_AMOUNT - 1


# Saldo -----------------------------------------------------------------------------------------


def test_only_approved_moves_the_balance() -> None:
    p = platform()
    attempts = [
        (op(local_date="1301"), None),
        (op(merchant="BAD"), None),
        (op(dn="9"), None),
        (pkg(package="PX"), None),
        (pkg(amount=1), None),
        (op(amount=3), None),
        (pkg(dn=OTHER), None),
        (op(), Cause.PLATFORM_UNAVAILABLE),
        (pkg(), Cause.DATABASE_UNAVAILABLE),
    ]
    for operation, fault in attempts:
        assert p.process(operation, fault) is not Cause.APPROVED
        assert (p.balance(DN), p.balance(OTHER)) == (100, 0)


def test_validation_error_keeps_balances() -> None:
    p = platform()
    with pytest.raises(ValueError):
        p.process(op(amount=True))
    assert p.balance(DN) == 100


def test_platforms_are_independent() -> None:
    catalog = make_catalog()
    first, second = Platform(catalog), Platform(catalog)
    first.process(op(amount=500))
    assert first.balance(DN) == 600
    assert second.balance(DN) == 100
    assert catalog.subscribers[0].balance == 100


def test_catalog_balances_are_copied_at_creation() -> None:
    p = platform()
    p.process(op())
    assert Platform(make_catalog()).balance(DN) == 100


# Modelo propio y secuencias al azar ----------------------------------------------------------------


def model_cause(balances: dict[str, int], o: Operation) -> Cause:
    """Modelo escrito aparte: las nueve reglas en orden, sin compartir código con el módulo."""
    if o.local_date == "1301":
        return Cause.INVALID_DATETIME
    if o.merchant == "BAD":
        return Cause.MERCHANT_BLOCKED
    if o.dn not in balances:
        return Cause.INVALID_DN
    prices = {"P1": 50, "P2": 100, "P3": 150}
    if o.kind is PACKAGE:
        if o.package not in prices:
            return Cause.INVALID_PACKAGE
        if o.amount != prices[o.package]:
            return Cause.INVALID_AMOUNT
        if o.amount > balances[o.dn]:
            return Cause.INSUFFICIENT_BALANCE
    elif o.amount not in (50, 100, 500):
        return Cause.INVALID_AMOUNT
    return Cause.APPROVED


@pytest.mark.parametrize("seed", [20261230, 7])
def test_random_sequences_match_an_external_ledger(seed: int) -> None:
    rng = random.Random(seed)
    p = platform()
    ledger = {DN: 100, OTHER: 0}
    approved = 0
    for _ in range(1500):
        kind = rng.choice([RECHARGE, PACKAGE])
        package = rng.choice(["P1", "P2", "P3", "PX", None])
        amount = {"P1": 50, "P2": 100, "P3": 150}.get(package or "", 0) if kind is PACKAGE else 0
        if rng.random() < 0.2 or kind is RECHARGE:
            amount = rng.choice([0, 49, 50, 100, 150, 500, 501])
        operation = op(
            kind=kind,
            dn=rng.choice([DN, OTHER, "0000000003"]),
            amount=amount,
            merchant=rng.choice(["M1", "BAD"]) if rng.random() < 0.1 else "M1",
            package=package,
            local_date=rng.choice(["0102", "1301"]) if rng.random() < 0.1 else "0102",
        )
        fault = rng.choice([Cause.PLATFORM_UNAVAILABLE, Cause.DATABASE_UNAVAILABLE]) if rng.random() < 0.05 else None
        cause = p.process(operation, fault)
        expected = fault or model_cause(ledger, operation)
        assert cause is expected
        if cause is Cause.APPROVED:
            approved += 1
            ledger[operation.dn] += operation.amount if kind is RECHARGE else -operation.amount
        assert p.balance(DN) == ledger[DN]
        assert p.balance(OTHER) == ledger[OTHER]
        assert min(p.balance(DN), p.balance(OTHER)) >= 0
    assert approved > 100
