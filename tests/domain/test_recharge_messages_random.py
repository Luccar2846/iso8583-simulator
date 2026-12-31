"""Mensajes de recargas con azar determinista: bytes alterados y secuencias contra ``Platform`` (spec 035)."""

import random

import pytest

from iso8583sim.domain.recharge_messages import RechargeRequestError, RechargeResponder
from iso8583sim.domain.recharges import (
    NEUTRAL_CODES,
    Catalog,
    Cause,
    Operation,
    OperationKind,
    Package,
    Platform,
    Reversal,
    Subscriber,
)
from iso8583sim.features.codec import CodecError, Message, decode, encode

SEEDS = (20261230, 35)
DNS = ("0000000001", "0000000002", "0000000003")
CODES = dict(NEUTRAL_CODES)
LINK_TAIL = "0" * 22


def make_catalog() -> Catalog:
    return Catalog(
        subscribers=tuple(Subscriber(dn, 300) for dn in DNS),
        packages=(Package("P1", 50), Package("P2", 100)),
        recharge_amounts=(50, 100, 500),
        blocked_merchants=("BAD",),
    )


def purchase_message(op: Operation, with_package: bool) -> Message:
    fields = {
        2: op.dn,
        3: "210000" if op.kind is OperationKind.RECHARGE else "000000",
        4: f"{op.amount:012d}",
        7: op.transmitted_at,
        11: op.trace,
        12: op.local_time,
        13: op.local_date,
        18: "5999",
        22: "012",
        25: "00",
        32: "00000000001",
        37: "000000000001",
        41: "TERM0001",
        42: op.merchant.ljust(15),
        49: "840",
    }
    if with_package and op.package is not None:
        fields[48] = op.package
    return Message("0200", dict(sorted(fields.items())))


def reversal_message(rev: Reversal, mti: str) -> Message:
    fields = {
        2: rev.dn,
        3: "210000" if rev.kind is OperationKind.RECHARGE else "000000",
        4: f"{rev.amount:012d}",
        7: rev.transmitted_at,
        11: "000999",
        12: rev.local_time,
        13: rev.local_date,
        32: "00000000001",
        37: "000000000001",
        41: "TERM0001",
        42: rev.merchant.ljust(15),
        49: "840",
        90: f"0200{rev.original_trace}{rev.original_transmitted_at}{LINK_TAIL}",
    }
    return Message(mti, dict(sorted(fields.items())))


def random_time(rng: random.Random) -> tuple[str, str, str]:
    """Tres campos de tiempo; a veces uno de ellos es imposible."""
    date = f"{rng.randint(1, 12):02d}{rng.randint(1, 28):02d}"
    clock = f"{rng.randint(0, 23):02d}{rng.randint(0, 59):02d}{rng.randint(0, 59):02d}"
    transmitted, local_time, local_date = date + clock, clock, date
    roll = rng.randint(0, 29)
    if roll == 0:
        transmitted = "1399" + clock
    elif roll == 1:
        local_time = "246100"
    elif roll == 2:
        local_date = "0230"
    return transmitted, local_time, local_date


def random_operation(rng: random.Random, trace: int) -> Operation:
    kind = rng.choice((OperationKind.RECHARGE, OperationKind.PACKAGE))
    package = rng.choice(("P1", "P2", "P3", None)) if kind is OperationKind.PACKAGE else None
    price = {"P1": 50, "P2": 100}.get(package or "", 77)
    amount = price if kind is OperationKind.PACKAGE and rng.randint(0, 5) else rng.choice((50, 100, 500, 77))
    transmitted, local_time, local_date = random_time(rng)
    return Operation(
        kind=kind,
        dn=rng.choice(DNS + ("0000000009",)),
        amount=amount,
        merchant=rng.choice(("M1", "M2", "BAD", " M1")),
        package=package,
        transmitted_at=transmitted,
        local_time=local_time,
        local_date=local_date,
        trace=f"{trace:06d}",
    )


def random_reversal(rng: random.Random, history: list[Operation]) -> Reversal:
    base = rng.choice(history)
    transmitted, local_time, local_date = random_time(rng)
    changes = {"dn": base.dn, "amount": base.amount, "merchant": base.merchant}
    roll = rng.randint(0, 9)
    if roll == 0:
        changes["dn"] = rng.choice(DNS)
    elif roll == 1:
        changes["amount"] = rng.choice((50, 100, 500))
    return Reversal(
        kind=base.kind,
        dn=changes["dn"],
        amount=int(changes["amount"]),
        merchant=changes["merchant"],
        original_trace=base.trace if roll != 2 else "999999",
        original_transmitted_at=base.transmitted_at,
        transmitted_at=transmitted,
        local_time=local_time,
        local_date=local_date,
    )


@pytest.mark.parametrize("seed", SEEDS)
def test_sequence_of_purchases_and_reversals_matches_a_direct_platform(seed: int) -> None:
    rng = random.Random(seed)
    responder = RechargeResponder(make_catalog())
    direct = Platform(make_catalog())
    history: list[Operation] = []
    approved = 0
    seen: set[Cause] = set()
    for step in range(1200):
        fault = rng.choice((None,) * 18 + (Cause.PLATFORM_UNAVAILABLE, Cause.DATABASE_UNAVAILABLE))
        if history and rng.randint(0, 2) == 0:
            rev = random_reversal(rng, history)
            mti = rng.choice(("0400", "0401"))
            answer = responder.respond(reversal_message(rev, mti), fault)
            expected = direct.reverse(rev, fault)
            assert answer.response.mti == {"0400": "0410", "0401": "0411"}[mti]
            assert 38 not in answer.response.fields
        else:
            op = random_operation(rng, step + 1)
            answer = responder.respond(purchase_message(op, with_package=True), fault)
            expected = direct.process(op, fault)
            assert answer.response.mti == "0210"
            history.append(op)
            if expected is Cause.APPROVED:
                approved += 1
                assert answer.response.fields[38] == f"{approved:06d}"
            else:
                assert 38 not in answer.response.fields
        assert answer.cause is expected
        assert answer.response.fields[39] == CODES[expected]
        encode(answer.response)
        seen.add(expected)
    assert {
        Cause.APPROVED,
        Cause.INVALID_DATETIME,
        Cause.MERCHANT_BLOCKED,
        Cause.INVALID_DN,
        Cause.INVALID_PACKAGE,
        Cause.INVALID_AMOUNT,
        Cause.REVERSAL_MISMATCH,
        Cause.ALREADY_REVERSED,
        Cause.PLATFORM_UNAVAILABLE,
    } <= seen


def valid_requests(rng: random.Random) -> list[Message]:
    """Peticiones válidas de las tres clases, con y sin DE 48."""
    messages = []
    for index in range(40):
        op = random_operation(rng, index + 1)
        messages.append(purchase_message(op, with_package=index % 2 == 0))
        rev = Reversal(
            op.kind, op.dn, op.amount, op.merchant, op.trace, op.transmitted_at, "0102040000", "040000", "0103"
        )
        messages.append(reversal_message(rev, "0400" if index % 2 else "0401"))
    return messages


@pytest.mark.parametrize("seed", SEEDS)
def test_altered_bytes_always_give_an_answer_or_a_known_error(seed: int) -> None:
    rng = random.Random(seed)
    requests = valid_requests(rng)
    answered = rejected = undecodable = 0
    for _ in range(1200):
        data = bytearray(encode(rng.choice(requests)))
        position = rng.randrange(len(data))
        data[position] = rng.randrange(256)
        try:
            message = decode(bytes(data))
        except CodecError:
            undecodable += 1
            continue
        responder = RechargeResponder(make_catalog())
        try:
            answer = responder.respond(message)
        except RechargeRequestError:
            rejected += 1
            continue
        answered += 1
        encode(answer.response)
        assert answer.response.fields[39] == CODES[answer.cause]
    assert answered > 0
    assert rejected > 0
    assert undecodable > 0
