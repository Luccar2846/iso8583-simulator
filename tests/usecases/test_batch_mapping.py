"""Mapeo Transaction -> (0200, 0210): valores esperados escritos a mano, un campo distinto cada uno."""

import dataclasses
from datetime import datetime

import pytest

from iso8583sim.usecases.batch import transaction_to_messages
from iso8583sim.features.codec import Message
from iso8583sim.features.generation import ACCEPTORS, Transaction, build_card_pool

_CARD = dataclasses.replace(build_card_pool(1, 10)[0], pan="9990000000000001")
_ACCEPTOR = dataclasses.replace(
    ACCEPTORS[0],
    merchant_id="MERCHANT0000042",
    terminal_id="TERM0077",
    acquirer_id="40000000009",
    mcc="5733",
)


def _tx(**changes: object) -> Transaction:
    base = Transaction(
        timestamp=datetime(2026, 3, 4, 5, 6, 7),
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


REQUEST_FIELDS = {
    2: "9990000000000001",
    3: "010000",
    4: "000000012345",
    7: "0304050607",
    11: "000123",
    12: "050607",
    13: "0304",
    18: "5733",
    22: "071",
    25: "59",
    32: "40000000009",
    37: "606005000123",
    41: "TERM0077",
    42: "MERCHANT0000042",
    49: "484",
}
RESPONSE_FIELDS = {
    2: "9990000000000001",
    3: "010000",
    4: "000000012345",
    7: "0304050607",
    11: "000123",
    12: "050607",
    13: "0304",
    32: "40000000009",
    37: "606005000123",
    38: "A1B2C3",
    39: "00",
    41: "TERM0077",
    42: "MERCHANT0000042",
    49: "484",
}


def test_approved_transaction_maps_every_field() -> None:
    request, response = transaction_to_messages(_tx())
    assert request == Message("0200", REQUEST_FIELDS)
    assert response == Message("0210", RESPONSE_FIELDS)


def test_returns_a_pair_of_messages() -> None:
    result = transaction_to_messages(_tx())
    assert type(result) is tuple
    assert len(result) == 2
    assert all(type(message) is Message for message in result)


@pytest.mark.parametrize("code", ["51", "05", "91", "55", "61", "96"])
def test_declined_response_has_de39_and_no_de38(code: str) -> None:
    # auth_code presente: lo que decide DE 38 es el codigo de respuesta, no la presencia del dato
    _, response = transaction_to_messages(_tx(response_code=code, auth_code="A1B2C3"))
    assert 38 not in response.fields
    assert response.fields[39] == code
    assert set(response.fields) == set(RESPONSE_FIELDS) - {38}


def test_declined_with_no_auth_code() -> None:
    _, response = transaction_to_messages(_tx(response_code="51", auth_code=None))
    assert response.fields == {k: v for k, v in RESPONSE_FIELDS.items() if k != 38} | {39: "51"}


def test_request_never_carries_response_fields() -> None:
    request, _ = transaction_to_messages(_tx())
    assert 38 not in request.fields
    assert 39 not in request.fields


def test_no_field_48_in_either_message() -> None:
    request, response = transaction_to_messages(_tx())
    assert 48 not in request.fields
    assert 48 not in response.fields


@pytest.mark.parametrize(
    ("amount", "expected"),
    [(500, "000000000500"), (1_000_000, "000001000000"), (7, "000000000007")],
)
def test_amount_is_zero_padded_to_12_digits(amount: int, expected: str) -> None:
    request, response = transaction_to_messages(_tx(amount=amount))
    assert request.fields[4] == expected
    assert response.fields[4] == expected


@pytest.mark.parametrize(
    ("timestamp", "de7", "de12", "de13"),
    [
        (datetime(2026, 12, 31, 23, 59, 58), "1231235958", "235958", "1231"),
        (datetime(2026, 1, 2, 3, 4, 5), "0102030405", "030405", "0102"),
        (datetime(2026, 10, 11, 12, 13, 14), "1011121314", "121314", "1011"),
        (datetime(2027, 3, 4, 5, 6, 7), "0304050607", "050607", "0304"),
    ],
)
def test_date_and_time_fields_come_from_the_timestamp(
    timestamp: datetime, de7: str, de12: str, de13: str
) -> None:
    request, response = transaction_to_messages(_tx(timestamp=timestamp))
    for message in (request, response):
        assert message.fields[7] == de7
        assert message.fields[12] == de12
        assert message.fields[13] == de13


def test_response_repeats_the_shared_fields_of_the_request() -> None:
    request, response = transaction_to_messages(_tx())
    shared = set(request.fields) & set(response.fields)
    assert shared == {2, 3, 4, 7, 11, 12, 13, 32, 37, 41, 42, 49}
    for field in shared:
        assert request.fields[field] == response.fields[field]


def test_messages_do_not_share_their_field_dictionary() -> None:
    request, response = transaction_to_messages(_tx())
    assert request.fields is not response.fields
