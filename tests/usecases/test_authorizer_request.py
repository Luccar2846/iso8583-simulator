"""Pruebas de aislamiento de la validación de la petición y de filas de cuentas (spec 018, reparación)."""

import enum
from typing import NamedTuple

import pytest

from iso8583sim.usecases.authorizer import (
    Account,
    Authorizer,
    InvalidAccountError,
    InvalidRequestError,
)
from iso8583sim.features.codec import CodecError, Message, decode, encode

PAN = "4111111111111111"


def account(**overrides):
    values = {
        "pan": PAN,
        "status": "active",
        "currency": "840",
        "available": 90000,
        "ecom_enabled": True,
        "atm_daily_limit": 30000,
    }
    values.update(overrides)
    return Account(**values)


def fields_0200():
    return {
        2: PAN,
        3: "000000",
        4: "000000012345",
        7: "0615101010",
        11: "777777",
        12: "101010",
        13: "0615",
        18: "5411",
        22: "051",
        25: "00",
        32: "12345678901",
        37: "000000000001",
        41: "TERM0001",
        42: "MERCHANT0000001",
        49: "840",
    }


def codec_valid(mti, extra):
    fields = fields_0200()
    fields.update(extra)
    message = Message(mti, dict(sorted(fields.items())))
    # el mensaje es válido para el códec: solo el MTI lo distingue
    assert decode(encode(message)) == message
    return message


def test_control_valid_0200_is_accepted():
    az = Authorizer((account(),))
    assert az.authorize(codec_valid("0200", {})).fields[39] == "00"


@pytest.mark.parametrize(
    "message",
    [
        codec_valid("0400", {90: "0" * 42}),
        codec_valid("0210", {38: "000001", 39: "00"}),
    ],
    ids=["0400", "0210"],
)
def test_mti_not_0200_with_codec_valid_message(message):
    az = Authorizer((account(),))
    with pytest.raises(InvalidRequestError) as info:
        az.authorize(message)
    assert not isinstance(info.value, CodecError)
    assert az.available(PAN) == 90000
    assert az.atm_used(PAN, "0615") == 0
    assert az.authorize(codec_valid("0200", {})).fields[38] == "000001"


def test_message_subclass_with_valid_0200_rejected():
    class Sub(Message):
        pass

    base = codec_valid("0200", {})
    az = Authorizer((account(),))
    with pytest.raises(InvalidRequestError):
        az.authorize(Sub("0200", dict(base.fields)))
    assert az.authorize(base).fields[38] == "000001"


@pytest.mark.parametrize("missing", [2, 3, 4, 7, 11, 12, 13, 32, 37, 41, 42, 49])
def test_missing_mandatory_field_is_invalid_request(missing):
    fields = fields_0200()
    del fields[missing]
    az = Authorizer((account(),))
    with pytest.raises(InvalidRequestError) as info:
        az.authorize(Message("0200", dict(sorted(fields.items()))))
    assert not isinstance(info.value, CodecError)
    assert az.authorize(codec_valid("0200", {})).fields[38] == "000001"


# ---------- filas de cuentas: subclases (tipo exacto) ----------


class PanTuple(NamedTuple):
    first: Account


class Str2(str):
    pass


class Level(enum.IntEnum):
    ONE = 1


def test_row1_tuple_subclass_rejected():
    with pytest.raises(InvalidAccountError) as info:
        Authorizer(PanTuple(account()))
    assert (info.value.index, info.value.field) == (None, "accounts")


def test_row3_str_subclass_rejected():
    with pytest.raises(InvalidAccountError) as info:
        Authorizer((account(pan=Str2("123")),))
    assert (info.value.index, info.value.field) == (0, "pan")


def test_row4_str_subclass_rejected():
    with pytest.raises(InvalidAccountError) as info:
        Authorizer((account(status=Str2("active")),))
    assert (info.value.index, info.value.field) == (0, "status")


def test_row5_str_subclass_rejected():
    with pytest.raises(InvalidAccountError) as info:
        Authorizer((account(currency=Str2("840")),))
    assert (info.value.index, info.value.field) == (0, "currency")


@pytest.mark.parametrize("name", ["available", "atm_daily_limit"])
def test_rows_6_8_int_subclass_rejected(name):
    with pytest.raises(InvalidAccountError) as info:
        Authorizer((account(**{name: Level.ONE}),))
    assert (info.value.index, info.value.field) == (0, name)


def test_row9_duplicate_is_checked_after_all_own_rows_of_that_account():
    # la repetida tiene todos sus campos válidos: gana la fila 9 con su posición
    with pytest.raises(InvalidAccountError) as info:
        Authorizer((account(), account(available=0)))
    assert (info.value.index, info.value.field) == (1, "pan")
