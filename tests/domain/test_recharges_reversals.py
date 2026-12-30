"""Reversos de recargas y de compras de paquetes: errores, reglas en orden, saldo y azar (spec 034)."""

import dataclasses
import random
from collections.abc import Callable

import pytest

from iso8583sim.domain.recharges import (
    MAX_OPERATION_AMOUNT,
    Catalog,
    Cause,
    Operation,
    OperationKind,
    Package,
    Platform,
    Reversal,
    Subscriber,
)
from iso8583sim.features.generation import InvalidParameterError

DN = "0000000001"
OTHER = "0000000002"
PACKAGE = OperationKind.PACKAGE
RECHARGE = OperationKind.RECHARGE


def make_platform(balance: int = 100) -> Platform:
    return Platform(
        Catalog(
            subscribers=(Subscriber(DN, balance), Subscriber(OTHER, 500)),
            packages=(Package("P1", 50), Package("P2", 100)),
            recharge_amounts=(50, 100, 500),
            blocked_merchants=("BAD",),
        )
    )


def recharge(**changes: object) -> Operation:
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


def purchase(**changes: object) -> Operation:
    values: dict[str, object] = {"kind": PACKAGE, "package": "P1", "amount": 50}
    values.update(changes)
    return recharge(**values)


def reversal_of(op: Operation, **changes: object) -> Reversal:
    base = Reversal(
        kind=op.kind,
        dn=op.dn,
        amount=op.amount,
        merchant=op.merchant,
        original_trace=op.trace,
        original_transmitted_at=op.transmitted_at,
        transmitted_at="0102030406",
        local_time="030406",
        local_date="0102",
    )
    return dataclasses.replace(base, **changes)


def call(function: Callable[..., object], *args: object) -> object:
    """Llama con argumentos de tipo equivocado a propósito, sin ocultar nada al verificador de tipos."""
    return function(*args)


def approve(p: Platform, op: Operation) -> None:
    assert p.process(op) is Cause.APPROVED


def test_reversal_is_frozen_with_ordered_fields() -> None:
    names = [f.name for f in dataclasses.fields(Reversal)]
    assert names == [
        "kind",
        "dn",
        "amount",
        "merchant",
        "original_trace",
        "original_transmitted_at",
        "transmitted_at",
        "local_time",
        "local_date",
    ]
    sample = reversal_of(recharge())
    for name in names:
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(sample, name, None)


def test_operation_trace_is_the_last_field_without_default() -> None:
    field = dataclasses.fields(Operation)[-1]
    assert field.name == "trace"
    assert field.default is dataclasses.MISSING
    assert field.default_factory is dataclasses.MISSING


# --- errores -----------------------------------------------------------------


def test_process_rejects_a_trace_that_is_not_text() -> None:
    p = make_platform()
    for bad in (None, 1, b"1", True):
        with pytest.raises(InvalidParameterError) as info:
            p.process(recharge(trace=bad))
        assert info.value.parameter == "trace"
        assert str(info.value) == "trace no es válido en la operación"
    assert p.balance(DN) == 100


def test_process_accepts_an_empty_trace_and_trace_goes_before_fault() -> None:
    p = make_platform()
    approve(p, recharge(trace=""))
    with pytest.raises(InvalidParameterError) as info:
        p.process(recharge(trace=1), fault=Cause.APPROVED)
    assert info.value.parameter == "trace"


def test_reversal_must_be_a_reversal() -> None:
    p = make_platform()
    for bad in (None, recharge(), "x"):
        with pytest.raises(InvalidParameterError) as info:
            call(p.reverse, bad)
        assert info.value.parameter == "reversal"
        assert str(info.value) == "reversal debe ser un Reversal"


FIELD_NAMES = [f.name for f in dataclasses.fields(Reversal)]
WRONG_VALUES: dict[str, tuple[object, ...]] = {
    "kind": (None, "recharge", 1),
    "dn": (None, 1, b"1"),
    "amount": (-1, MAX_OPERATION_AMOUNT + 1, 1.0, "1", True, None),
    "merchant": (None, 1),
    "original_trace": (None, 1),
    "original_transmitted_at": (None, 1),
    "transmitted_at": (None, 1),
    "local_time": (None, 1),
    "local_date": (None, 1),
}


@pytest.mark.parametrize("name", FIELD_NAMES)
def test_each_reversal_field_is_validated_alone(name: str) -> None:
    p = make_platform()
    for bad in WRONG_VALUES[name]:
        with pytest.raises(InvalidParameterError) as info:
            p.reverse(reversal_of(recharge(), **{name: bad}))
        assert info.value.parameter == name
        assert str(info.value) == f"{name} no es válido en el reverso"


def test_reversal_amount_limits_are_valid_types() -> None:
    p = make_platform()
    for amount in (0, MAX_OPERATION_AMOUNT):
        assert p.reverse(reversal_of(recharge(), amount=amount)) is Cause.REVERSAL_MISMATCH


def test_reversal_fields_are_checked_in_order() -> None:
    p = make_platform()
    values = {name: WRONG_VALUES[name][0] for name in FIELD_NAMES}
    for index, name in enumerate(FIELD_NAMES):
        later = {n: values[n] for n in FIELD_NAMES[index:]}
        with pytest.raises(InvalidParameterError) as info:
            p.reverse(reversal_of(recharge(), **later), fault=Cause.APPROVED)
        assert info.value.parameter == name


def test_reversal_fault_is_validated_last() -> None:
    p = make_platform()
    original = recharge()
    for bad in (Cause.APPROVED, Cause.INVALID_DN, "platform_unavailable", 1):
        with pytest.raises(InvalidParameterError) as info:
            call(p.reverse, reversal_of(original), bad)
        assert info.value.parameter == "fault"
        assert str(info.value) == "fault debe ser platform_unavailable o database_unavailable"
    for good in (None, Cause.PLATFORM_UNAVAILABLE, Cause.DATABASE_UNAVAILABLE):
        p.reverse(reversal_of(original), good)


def test_error_messages_never_show_the_values() -> None:
    p = make_platform()
    secret = "9876543210123"
    for name in ("dn", "merchant", "original_trace", "kind"):
        wrong = 7 if name == "dn" else None
        with pytest.raises(InvalidParameterError) as info:
            p.reverse(reversal_of(recharge(), **{"amount": secret, name: wrong}))
        assert secret not in str(info.value)
    with pytest.raises(InvalidParameterError) as info:
        p.process(recharge(dn=secret, trace=5))
    assert secret not in str(info.value)


def test_validation_error_changes_nothing() -> None:
    p = make_platform()
    original = recharge()
    approve(p, original)
    with pytest.raises(InvalidParameterError):
        p.reverse(reversal_of(original, dn=5))
    assert p.balance(DN) == 200
    assert p.reverse(reversal_of(original)) is Cause.APPROVED
    assert p.balance(DN) == 100


# --- reglas ------------------------------------------------------------------


def test_reversing_a_recharge_subtracts_and_a_package_adds() -> None:
    p = make_platform()
    original = recharge()
    approve(p, original)
    assert p.balance(DN) == 200
    assert p.reverse(reversal_of(original)) is Cause.APPROVED
    assert p.balance(DN) == 100
    bought = purchase()
    approve(p, bought)
    assert p.balance(DN) == 50
    assert p.reverse(reversal_of(bought)) is Cause.APPROVED
    assert p.balance(DN) == 100
    assert p.balance(OTHER) == 500


def test_faults_win_and_change_nothing() -> None:
    p = make_platform()
    original = recharge()
    approve(p, original)
    for fault in (Cause.PLATFORM_UNAVAILABLE, Cause.DATABASE_UNAVAILABLE):
        assert p.reverse(reversal_of(original), fault) is fault
        assert p.reverse(reversal_of(original, local_date="1301", dn=OTHER), fault) is fault
    assert p.balance(DN) == 200
    assert p.reverse(reversal_of(original)) is Cause.APPROVED


@pytest.mark.parametrize("field", ["transmitted_at", "local_time", "local_date"])
def test_invalid_time_of_the_reversal_wins_over_mismatch_and_changes_nothing(field: str) -> None:
    p = make_platform()
    original = recharge()
    approve(p, original)
    bad = {"transmitted_at": "1301000000", "local_time": "240000", "local_date": "0230"}[field]
    assert p.reverse(reversal_of(original, **{field: bad})) is Cause.INVALID_DATETIME
    assert p.reverse(reversal_of(original, **{field: bad}, dn=OTHER)) is Cause.INVALID_DATETIME
    assert p.balance(DN) == 200
    assert p.reverse(reversal_of(original)) is Cause.APPROVED


def test_reversal_dates_use_the_same_rule_as_process() -> None:
    p = make_platform()
    original = recharge()
    approve(p, original)
    ok = reversal_of(original, local_date="0229", local_time="235959", transmitted_at="1231235959")
    assert p.reverse(ok) is Cause.APPROVED
    for short in ("010203040", "01020304050", "010203040a", "０１０２０３０４０５"):
        approve(p, original)
        assert p.reverse(reversal_of(original, transmitted_at=short)) is Cause.INVALID_DATETIME


def test_time_of_the_original_and_of_the_reversal_are_different_things() -> None:
    p = make_platform()
    original = recharge()
    approve(p, original)
    same = reversal_of(original, transmitted_at=original.transmitted_at, local_time=original.local_time)
    assert p.reverse(same) is Cause.APPROVED
    approve(p, original)
    assert p.reverse(reversal_of(original, original_transmitted_at="0102030406")) is Cause.REVERSAL_MISMATCH
    assert p.reverse(reversal_of(original, transmitted_at="0102030400")) is Cause.APPROVED


def test_original_transmission_time_is_only_compared() -> None:
    p = make_platform()
    original = recharge(transmitted_at="0102030405")
    approve(p, original)
    assert p.reverse(reversal_of(original, original_transmitted_at="9999999999")) is Cause.REVERSAL_MISMATCH
    assert p.reverse(reversal_of(original, original_transmitted_at="")) is Cause.REVERSAL_MISMATCH


MISMATCHES: dict[str, object] = {
    "kind": PACKAGE,
    "dn": OTHER,
    "amount": 101,
    "merchant": "M2",
    "original_trace": "000002",
    "original_transmitted_at": "0102030406",
}


@pytest.mark.parametrize("name", list(MISMATCHES))
def test_each_of_the_six_data_must_match_alone(name: str) -> None:
    p = make_platform()
    original = recharge()
    approve(p, original)
    approve(p, purchase(trace="000009"))
    other_reversal = reversal_of(original, **{name: MISMATCHES[name]})
    assert p.reverse(other_reversal) is Cause.REVERSAL_MISMATCH
    assert p.balance(DN) == 150
    assert p.reverse(reversal_of(original)) is Cause.APPROVED


def test_package_kind_differs_from_recharge_with_the_same_other_data() -> None:
    p = make_platform()
    approve(p, purchase(amount=50))
    approve(p, recharge(amount=50))
    assert p.reverse(reversal_of(recharge(amount=50), kind=PACKAGE)) is Cause.APPROVED
    assert p.reverse(reversal_of(recharge(amount=50), kind=PACKAGE)) is Cause.ALREADY_REVERSED
    assert p.reverse(reversal_of(recharge(amount=50))) is Cause.APPROVED


def test_nothing_approved_means_mismatch() -> None:
    p = make_platform()
    assert p.reverse(reversal_of(recharge())) is Cause.REVERSAL_MISMATCH
    assert p.balance(DN) == 100


def test_rejected_operations_cannot_be_reversed() -> None:
    p = make_platform()
    rejected = (
        recharge(amount=77),
        recharge(merchant="BAD"),
        recharge(dn="5"),
        purchase(amount=500, package="P1"),
        recharge(transmitted_at="1301000000"),
        purchase(package="P2", amount=100, dn=OTHER, merchant="BAD"),
    )
    for op in rejected:
        assert p.process(op) is not Cause.APPROVED
    for fault in (Cause.PLATFORM_UNAVAILABLE, Cause.DATABASE_UNAVAILABLE):
        assert p.process(recharge(trace="F"), fault) is fault
        assert p.reverse(reversal_of(recharge(trace="F"))) is Cause.REVERSAL_MISMATCH
    poor = make_platform(10)
    assert poor.process(purchase()) is Cause.INSUFFICIENT_BALANCE
    assert poor.reverse(reversal_of(purchase())) is Cause.REVERSAL_MISMATCH
    for op in rejected:
        if op.dn == DN:
            assert p.reverse(reversal_of(op)) is Cause.REVERSAL_MISMATCH
    assert p.balance(DN) == 100


def test_mismatch_is_checked_before_already_reversed() -> None:
    p = make_platform()
    original = recharge()
    approve(p, original)
    assert p.reverse(reversal_of(original)) is Cause.APPROVED
    assert p.reverse(reversal_of(original, amount=99)) is Cause.REVERSAL_MISMATCH
    assert p.reverse(reversal_of(original, dn=OTHER)) is Cause.REVERSAL_MISMATCH
    assert p.reverse(reversal_of(original)) is Cause.ALREADY_REVERSED


def test_second_reversal_is_already_reversed_and_changes_nothing() -> None:
    p = make_platform()
    for original in (recharge(), purchase()):
        approve(p, original)
        before = p.balance(DN)
        assert p.reverse(reversal_of(original)) is Cause.APPROVED
        after = p.balance(DN)
        assert after != before
        for _ in range(2):
            assert p.reverse(reversal_of(original)) is Cause.ALREADY_REVERSED
        assert p.balance(DN) == after


def test_already_reversed_wins_over_insufficient_balance() -> None:
    p = make_platform(0)
    original = recharge()
    approve(p, original)
    assert p.reverse(reversal_of(original)) is Cause.APPROVED
    approve(p, recharge(trace="2", amount=500))
    assert p.reverse(reversal_of(original)) is Cause.ALREADY_REVERSED


def test_same_request_approved_twice_admits_two_reversals() -> None:
    p = make_platform()
    original = recharge()
    approve(p, original)
    approve(p, original)
    assert p.balance(DN) == 300
    assert p.reverse(reversal_of(original)) is Cause.APPROVED
    assert p.reverse(reversal_of(original)) is Cause.APPROVED
    assert p.reverse(reversal_of(original)) is Cause.ALREADY_REVERSED
    assert p.balance(DN) == 100


def test_approving_again_after_the_reversal_admits_another() -> None:
    p = make_platform()
    original = purchase()
    approve(p, original)
    assert p.reverse(reversal_of(original)) is Cause.APPROVED
    assert p.reverse(reversal_of(original)) is Cause.ALREADY_REVERSED
    approve(p, original)
    assert p.reverse(reversal_of(original)) is Cause.APPROVED
    assert p.reverse(reversal_of(original)) is Cause.ALREADY_REVERSED
    assert p.balance(DN) == 100


def test_recharge_reversal_balance_limit_both_sides() -> None:
    p = make_platform(0)
    original = recharge(amount=100)
    approve(p, original)
    approve(p, purchase(amount=100, package="P2", trace="2"))
    assert p.balance(DN) == 0
    assert p.reverse(reversal_of(original)) is Cause.INSUFFICIENT_BALANCE
    assert p.balance(DN) == 0
    approve(p, recharge(amount=50, trace="3"))
    assert p.balance(DN) == 50
    assert p.reverse(reversal_of(original)) is Cause.INSUFFICIENT_BALANCE
    assert p.balance(DN) == 50
    approve(p, recharge(amount=50, trace="4"))
    assert p.balance(DN) == 100
    assert p.reverse(reversal_of(original)) is Cause.APPROVED
    assert p.balance(DN) == 0


def test_insufficient_balance_is_retried_and_does_not_consume_the_original() -> None:
    p = make_platform(0)
    original = recharge()
    approve(p, original)
    approve(p, purchase(amount=100, package="P2", trace="2"))
    for _ in range(2):
        assert p.reverse(reversal_of(original)) is Cause.INSUFFICIENT_BALANCE
    approve(p, recharge(trace="3"))
    assert p.reverse(reversal_of(original)) is Cause.APPROVED
    assert p.reverse(reversal_of(original)) is Cause.ALREADY_REVERSED


def test_package_reversal_ignores_balance_and_has_no_upper_limit() -> None:
    p = make_platform(50)
    original = purchase()
    approve(p, original)
    assert p.balance(DN) == 0
    assert p.reverse(reversal_of(original)) is Cause.APPROVED
    assert p.balance(DN) == 50


def test_failed_reversals_do_not_consume_the_original() -> None:
    p = make_platform()
    original = recharge()
    approve(p, original)
    p.reverse(reversal_of(original), Cause.PLATFORM_UNAVAILABLE)
    p.reverse(reversal_of(original, local_date="9999"))
    p.reverse(reversal_of(original, amount=1))
    assert p.reverse(reversal_of(original)) is Cause.APPROVED
    assert p.balance(DN) == 100


def test_reversal_does_not_look_at_blocked_merchants_or_the_package() -> None:
    p = Platform(
        Catalog(
            subscribers=(Subscriber(DN, 100),),
            packages=(Package("P1", 50),),
            recharge_amounts=(100,),
            blocked_merchants=("M1",),
        )
    )
    assert p.reverse(reversal_of(recharge())) is Cause.REVERSAL_MISMATCH
    q = make_platform()
    original = purchase()
    approve(q, original)
    assert q.reverse(reversal_of(original, merchant="BAD")) is Cause.REVERSAL_MISMATCH
    blocked_later = Platform(
        Catalog(
            subscribers=(Subscriber(DN, 100),),
            packages=(Package("P1", 50),),
            recharge_amounts=(100,),
            blocked_merchants=(),
        )
    )
    approve(blocked_later, recharge(merchant="BAD"))
    assert blocked_later.reverse(reversal_of(recharge(merchant="BAD"))) is Cause.APPROVED


def test_two_purchases_with_different_trace_are_told_apart() -> None:
    p = make_platform(200)
    first, second = purchase(trace="A"), purchase(trace="B")
    approve(p, first)
    approve(p, second)
    assert p.reverse(reversal_of(first)) is Cause.APPROVED
    assert p.reverse(reversal_of(first)) is Cause.ALREADY_REVERSED
    assert p.reverse(reversal_of(second)) is Cause.APPROVED
    assert p.balance(DN) == 200


def test_empty_trace_is_a_valid_identifier() -> None:
    p = make_platform()
    original = recharge(trace="")
    approve(p, original)
    assert p.reverse(reversal_of(original, original_trace="0")) is Cause.REVERSAL_MISMATCH
    assert p.reverse(reversal_of(original)) is Cause.APPROVED


def test_each_platform_remembers_only_its_own_operations() -> None:
    first, second = make_platform(), make_platform()
    original = recharge()
    approve(first, original)
    assert second.reverse(reversal_of(original)) is Cause.REVERSAL_MISMATCH
    assert second.balance(DN) == 100
    assert first.reverse(reversal_of(original)) is Cause.APPROVED
    approve(second, original)
    assert second.reverse(reversal_of(original)) is Cause.APPROVED


def test_two_failing_rules_the_first_decides() -> None:
    p = make_platform(0)
    original = recharge()
    approve(p, original)
    approve(p, purchase(amount=100, package="P2", trace="2"))
    bad_time = reversal_of(original, local_time="999999")
    assert p.reverse(bad_time) is Cause.INVALID_DATETIME
    assert p.reverse(dataclasses.replace(bad_time, dn=OTHER)) is Cause.INVALID_DATETIME
    assert p.reverse(reversal_of(original, dn=OTHER)) is Cause.REVERSAL_MISMATCH
    assert p.reverse(reversal_of(original)) is Cause.INSUFFICIENT_BALANCE


def test_other_subscribers_balance_is_not_used() -> None:
    p = make_platform(0)
    original = recharge()
    approve(p, original)
    approve(p, purchase(amount=100, package="P2", trace="2"))
    assert p.balance(OTHER) == 500
    assert p.reverse(reversal_of(original)) is Cause.INSUFFICIENT_BALANCE
    assert p.balance(OTHER) == 500


# --- azar --------------------------------------------------------------------


@pytest.mark.parametrize("seed", [20261230, 34])
def test_random_sequences_match_an_external_ledger(seed: int) -> None:
    rng = random.Random(seed)
    p = make_platform(300)
    balances = {DN: 300, OTHER: 500}
    approved: list[Operation] = []
    reversed_count: dict[int, int] = {}
    traces = ("A", "B", "C")
    for step in range(1200):
        dn = rng.choice((DN, OTHER))
        if rng.random() < 0.5 or not approved:
            amount = rng.choice((50, 100, 500))
            if rng.random() < 0.5:
                op = recharge(dn=dn, amount=amount, trace=rng.choice(traces))
            else:
                op = purchase(dn=dn, amount=50, trace=rng.choice(traces))
            expect_ok = op.kind is RECHARGE or balances[dn] >= op.amount
            result = p.process(op)
            assert (result is Cause.APPROVED) == expect_ok
            if expect_ok:
                balances[dn] += op.amount if op.kind is RECHARGE else -op.amount
                approved.append(op)
        else:
            target = rng.choice(approved)
            if rng.random() < 0.2:
                target = dataclasses.replace(target, trace="Z")
            matching = [i for i, o in enumerate(approved) if o == target]
            free = [i for i in matching if reversed_count.get(i, 0) == 0]
            if not matching:
                expected = Cause.REVERSAL_MISMATCH
            elif not free:
                expected = Cause.ALREADY_REVERSED
            elif target.kind is RECHARGE and target.amount > balances[target.dn]:
                expected = Cause.INSUFFICIENT_BALANCE
            else:
                expected = Cause.APPROVED
            assert p.reverse(reversal_of(target)) is expected
            if expected is Cause.APPROVED:
                reversed_count[free[0]] = 1
                balances[target.dn] += -target.amount if target.kind is RECHARGE else target.amount
        for number, value in balances.items():
            assert p.balance(number) == value >= 0, step
