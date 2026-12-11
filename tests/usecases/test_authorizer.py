"""Pruebas del autorizador por reglas (spec 018)."""

import dataclasses

import pytest

from iso8583sim.usecases.authorizer import (
    STATUSES,
    Account,
    Authorizer,
    InvalidAccountError,
    InvalidRequestError,
)
from iso8583sim.features.codec import CodecError, Message, decode, encode

PAN = "4111111111111111"
OTHER_PAN = "5500000000000004"
AVAILABLE = 90000
LIMIT = 30000
AMOUNT = 12345
COPIED = (2, 3, 4, 7, 11, 12, 13, 32, 37, 41, 42, 49)


def account(**overrides):
    values = {
        "pan": PAN,
        "status": "active",
        "currency": "840",
        "available": AVAILABLE,
        "ecom_enabled": True,
        "atm_daily_limit": LIMIT,
    }
    values.update(overrides)
    return Account(**values)


def request(pan=PAN, kind="00", amount=AMOUNT, currency="840", cond="00", date="0615", stan="777777"):
    fields = {
        2: pan,
        3: kind + "0000",
        4: f"{amount:012d}",
        7: "0615101010",
        11: stan,
        12: "101010",
        13: date,
        18: "5411",
        22: "051",
        25: cond,
        32: "12345678901",
        37: "000000000001",
        41: "TERM0001",
        42: "MERCHANT0000001",
        49: currency,
    }
    return Message("0200", dict(sorted(fields.items())))


def auth(acc=None, **kw):
    return Authorizer((acc or account(),)).authorize(request(**kw))


def code(response):
    return response.fields[39]


# ---------- reglas aisladas ----------


def test_approved_default():
    assert code(auth()) == "00"


def test_r1_no_account():
    assert code(auth(pan=OTHER_PAN)) == "14"


@pytest.mark.parametrize(("status", "expected"), [("lost", "41"), ("stolen", "43"), ("blocked", "62")])
def test_status_codes(status, expected):
    assert code(auth(account(status=status))) == expected


def test_r5_unknown_type():
    assert code(auth(kind="02")) == "12"
    assert code(auth(kind="30")) == "12"


def test_type_uses_first_two_chars_only():
    r = request()
    r.fields[3] = "003000"
    assert code(Authorizer((account(),)).authorize(r)) == "00"
    r.fields[3] = "013000"
    assert code(Authorizer((account(),)).authorize(r)) == "00"
    r.fields[3] = "100000"
    assert code(Authorizer((account(),)).authorize(r)) == "12"


def test_r6_zero_amount():
    assert code(auth(amount=0)) == "13"


def test_r7_currency_mismatch():
    assert code(auth(currency="978")) == "57"


def test_r8_ecom_disabled():
    assert code(auth(account(ecom_enabled=False), cond="59")) == "57"


def test_r8_no_trigger():
    assert code(auth(account(ecom_enabled=False), cond="00")) == "00"
    assert code(auth(account(ecom_enabled=True), cond="59")) == "00"


def test_r9_atm_limit():
    assert code(auth(kind="01", amount=LIMIT + 1)) == "61"


def test_r9_only_for_atm():
    # una compra mayor al límite ATM pero dentro del disponible aprueba
    assert code(auth(kind="00", amount=LIMIT + 1)) == "00"


def test_r10_insufficient_funds():
    assert code(auth(amount=AVAILABLE + 1)) == "51"


# ---------- bordes y magnitudes ----------


def test_amount_equals_available_approves():
    az = Authorizer((account(),))
    assert code(az.authorize(request(amount=AVAILABLE))) == "00"
    assert az.available(PAN) == 0
    assert code(az.authorize(request(amount=1))) == "51"


def test_atm_edge_equals_limit_approves():
    az = Authorizer((account(),))
    assert code(az.authorize(request(kind="01", amount=LIMIT - 5))) == "00"
    assert code(az.authorize(request(kind="01", amount=5))) == "00"
    assert code(az.authorize(request(kind="01", amount=1))) == "61"


def test_available_zero_denies_any():
    assert code(auth(account(available=0), amount=1)) == "51"


def test_limit_zero_denies_atm_but_not_purchase():
    assert code(auth(account(atm_daily_limit=0), kind="01", amount=1)) == "61"
    assert code(auth(account(atm_daily_limit=0), kind="00", amount=1)) == "00"


def test_only_limit_reaches_atm():
    # disponible alto, límite bajo: gana 61; disponible bajo y límite alto: gana 51
    assert code(auth(account(available=500000, atm_daily_limit=1000), kind="01", amount=2000)) == "61"
    assert code(auth(account(available=1000, atm_daily_limit=500000), kind="01", amount=2000)) == "51"


def test_only_available_reaches_atm():
    assert code(auth(account(available=2000, atm_daily_limit=1000), kind="01", amount=1500)) == "61"
    assert code(auth(account(available=1500, atm_daily_limit=2000), kind="01", amount=1500)) == "00"


def test_pan_of_19_digits_works():
    pan = "1234567890123456789"
    r = request(pan=pan)
    assert code(Authorizer((account(pan=pan),)).authorize(r)) == "00"


# ---------- orden de las reglas ----------


def test_order_2_6():
    assert code(auth(account(status="lost"), amount=0)) == "41"


def test_order_3_5():
    assert code(auth(account(status="stolen"), kind="02")) == "43"


def test_order_4_5():
    assert code(auth(account(status="blocked"), kind="02")) == "62"


def test_order_4_7():
    assert code(auth(account(status="blocked"), currency="978")) == "62"


def test_order_5_6():
    assert code(auth(kind="02", amount=0)) == "12"


def test_order_6_7():
    assert code(auth(amount=0, currency="978")) == "13"


def test_order_7_9():
    assert code(auth(kind="01", amount=LIMIT + 1, currency="978")) == "57"


def test_order_7_10():
    assert code(auth(amount=AVAILABLE + 1, currency="978")) == "57"


def test_order_8_9():
    a = account(ecom_enabled=False)
    assert code(auth(a, kind="01", amount=LIMIT + 1, cond="59")) == "57"


def test_order_8_10():
    a = account(ecom_enabled=False)
    assert code(auth(a, amount=AVAILABLE + 1, cond="59")) == "57"


def test_order_9_10():
    a = account(available=1000, atm_daily_limit=500)
    assert code(auth(a, kind="01", amount=2000)) == "61"


def test_order_1_vs_others_missing_account_with_bad_request():
    assert code(auth(pan=OTHER_PAN, kind="02", amount=0)) == "14"


# ---------- memoria ----------


def test_memory_sequence():
    az = Authorizer((account(), account(pan=OTHER_PAN, available=70000, atm_daily_limit=20000)))
    # contador empieza en 000001, distinto del STAN
    r = az.authorize(request(kind="01", amount=10000, stan="000005"))
    assert code(r) == "00" and r.fields[38] == "000001"
    assert az.available(PAN) == AVAILABLE - 10000
    assert az.atm_used(PAN, "0615") == 10000
    # compra aprobada: baja disponible, no suma al límite ATM
    r = az.authorize(request(kind="00", amount=5000, stan="000001"))
    assert r.fields[38] == "000002"
    assert az.available(PAN) == AVAILABLE - 15000
    assert az.atm_used(PAN, "0615") == 10000
    # las compras no consumen el límite: un retiro hasta completar el límite aprueba
    r = az.authorize(request(kind="01", amount=20000, stan="000003"))
    assert r.fields[38] == "000003"
    assert az.atm_used(PAN, "0615") == 30000
    # retiro denegado (límite): sin 38, sin cambios
    r = az.authorize(request(kind="01", amount=1, stan="000004"))
    assert code(r) == "61" and 38 not in r.fields
    assert az.atm_used(PAN, "0615") == 30000
    assert az.available(PAN) == AVAILABLE - 35000
    # denegada por fondos: tampoco cambia nada
    r = az.authorize(request(kind="00", amount=AVAILABLE, stan="000009"))
    assert code(r) == "51"
    assert az.available(PAN) == AVAILABLE - 35000
    # otro día: el límite empieza en 0
    r = az.authorize(request(kind="01", amount=30000, date="0616"))
    assert code(r) == "00" and r.fields[38] == "000004"
    assert az.atm_used(PAN, "0616") == 30000
    assert az.atm_used(PAN, "0615") == 30000
    # otro PAN no suma con el primero
    r = az.authorize(request(pan=OTHER_PAN, kind="01", amount=20000))
    assert code(r) == "00" and r.fields[38] == "000005"
    assert az.atm_used(OTHER_PAN, "0615") == 20000
    assert az.available(OTHER_PAN) == 50000
    assert az.atm_used(OTHER_PAN, "0616") == 0


def test_denied_atm_does_not_accumulate():
    az = Authorizer((account(),))
    assert code(az.authorize(request(kind="01", amount=LIMIT + 1))) == "61"
    assert az.atm_used(PAN, "0615") == 0
    # tras la denegación, un retiro igual al límite aún aprueba
    assert code(az.authorize(request(kind="01", amount=LIMIT))) == "00"


def test_denied_by_funds_atm_does_not_accumulate():
    az = Authorizer((account(available=1000, atm_daily_limit=5000),))
    assert code(az.authorize(request(kind="01", amount=2000))) == "51"
    assert az.atm_used(PAN, "0615") == 0


def test_counter_per_instance():
    a = Authorizer((account(),))
    a.authorize(request())
    b = Authorizer((account(),))
    assert b.authorize(request()).fields[38] == "000001"


def test_counter_skips_denials():
    az = Authorizer((account(),))
    assert az.authorize(request()).fields[38] == "000001"
    assert code(az.authorize(request(amount=0))) == "13"
    assert code(az.authorize(request(pan=OTHER_PAN))) == "14"
    assert az.authorize(request()).fields[38] == "000002"


def test_unknown_pan_queries():
    az = Authorizer((account(),))
    with pytest.raises(KeyError):
        az.available(OTHER_PAN)
    with pytest.raises(KeyError):
        az.atm_used(OTHER_PAN, "0615")
    assert az.atm_used(PAN, "0615") == 0
    assert az.available(PAN) == AVAILABLE


def test_accounts_not_mutated():
    a = account()
    az = Authorizer((a,))
    az.authorize(request())
    assert a == account()
    with pytest.raises(dataclasses.FrozenInstanceError):
        a.available = 1  # type: ignore[misc]


# ---------- respuesta ----------


def test_response_shape_approved():
    r = auth()
    assert r.mti == "0210"
    assert list(r.fields) == sorted(COPIED + (38, 39))
    req = request()
    for n in COPIED:
        assert r.fields[n] == req.fields[n]
    assert decode(encode(r)) == r


def test_response_shape_denied():
    r = auth(amount=0)
    assert list(r.fields) == sorted(COPIED + (39,))
    assert decode(encode(r)) == r
    for n in (18, 22, 25, 48):
        assert n not in r.fields


def test_request_unchanged_with_de48():
    req = request()
    req.fields[48] = "datos adicionales"
    req = Message("0200", dict(sorted(req.fields.items())))
    before = dict(req.fields)
    r = Authorizer((account(),)).authorize(req)
    assert req.fields == before
    assert 48 not in r.fields
    assert list(req.fields) == list(before)


def test_response_independent_of_request_dict():
    req = request()
    r = Authorizer((account(),)).authorize(req)
    req.fields[2] = "0"
    assert r.fields[2] == PAN


# ---------- peticiones inválidas ----------


def _bad_requests():
    missing = request()
    del missing.fields[41]
    non_numeric = request()
    non_numeric.fields[4] = "00000000ABCD"
    return {
        "not_message": {"mti": "0200"},
        "mti_0400": Message("0400", dict(request().fields)),
        "mti_0210": Message("0210", dict(request().fields)),
        "missing": missing,
        "non_numeric": non_numeric,
        "none": None,
    }


@pytest.mark.parametrize("name", list(_bad_requests()))
def test_invalid_request(name):
    az = Authorizer((account(),))
    with pytest.raises(InvalidRequestError) as info:
        az.authorize(_bad_requests()[name])
    assert not isinstance(info.value, CodecError)
    assert az.available(PAN) == AVAILABLE
    assert az.authorize(request()).fields[38] == "000001"


def test_message_subclass_rejected():
    class Sub(Message):
        pass

    with pytest.raises(InvalidRequestError):
        Authorizer((account(),)).authorize(Sub("0200", dict(request().fields)))


# ---------- validación de cuentas ----------


def bad(accounts):
    with pytest.raises(InvalidAccountError) as info:
        Authorizer(accounts)
    return info.value.index, info.value.field


def test_statuses_constant():
    assert STATUSES == ("active", "blocked", "lost", "stolen")


def test_invalid_account_error_is_value_error():
    assert issubclass(InvalidAccountError, ValueError)
    assert issubclass(InvalidRequestError, ValueError)


def test_empty_tuple_valid():
    az = Authorizer(())
    assert code(az.authorize(request())) == "14"


@pytest.mark.parametrize("accounts", [[account()], None, "x", {account()}])
def test_row1_not_tuple(accounts):
    assert bad(accounts) == (None, "accounts")


def test_row2_not_account():
    assert bad((account(), "x")) == (1, "account")


def test_row2_account_subclass_rejected():
    @dataclasses.dataclass(frozen=True)
    class Sub(Account):
        pass

    assert bad((Sub(PAN, "active", "840", 1, True, 1),)) == (0, "account")


@pytest.mark.parametrize("pan", ["", "1" * 20, "12a4", "١٢٣", 1234, None, " 123", "12 3", "-123"])
def test_row3_pan(pan):
    assert bad((account(pan=pan),)) == (0, "pan")


@pytest.mark.parametrize("pan", ["1", "1" * 19])
def test_row3_pan_valid_lengths(pan):
    Authorizer((account(pan=pan),))


@pytest.mark.parametrize("status", ["ACTIVE", "other", "", None, 1])
def test_row4_status(status):
    assert bad((account(status=status),)) == (0, "status")


@pytest.mark.parametrize("status", STATUSES)
def test_row4_valid_statuses(status):
    Authorizer((account(status=status),))


@pytest.mark.parametrize("currency", ["84", "8400", "ABC", "٨٤٠", 840, None, ""])
def test_row5_currency(currency):
    assert bad((account(currency=currency),)) == (0, "currency")


@pytest.mark.parametrize("value", [-1, True, False, 1.0, "1", None])
def test_row6_available(value):
    assert bad((account(available=value),)) == (0, "available")


@pytest.mark.parametrize("value", [0, 1, 1 << 70])
def test_row6_available_valid(value):
    Authorizer((account(available=value),))


@pytest.mark.parametrize("value", [1, 0, None, "True"])
def test_row7_ecom(value):
    assert bad((account(ecom_enabled=value),)) == (0, "ecom_enabled")


@pytest.mark.parametrize("value", [-1, True, False, 1.0, "1", None])
def test_row8_limit(value):
    assert bad((account(atm_daily_limit=value),)) == (0, "atm_daily_limit")


def test_row9_duplicate_pan_index_is_second():
    accounts = (account(), account(pan=OTHER_PAN), account())
    assert bad(accounts) == (2, "pan")


def test_pairs_of_rows_first_wins():
    pairs = [
        ({"pan": "x", "status": "q"}, "pan"),
        ({"status": "q", "currency": "x"}, "status"),
        ({"currency": "x", "available": -1}, "currency"),
        ({"available": -1, "ecom_enabled": 1}, "available"),
        ({"ecom_enabled": 1, "atm_daily_limit": -1}, "ecom_enabled"),
    ]
    for overrides, expected in pairs:
        assert bad((account(**overrides),)) == (0, expected)


def test_two_bad_accounts_first_wins():
    assert bad((account(status="q"), account(pan=OTHER_PAN, available=-1))) == (0, "status")
    assert bad((account(), account(pan="x"), account(pan=OTHER_PAN, available=-1))) == (1, "pan")


def test_own_field_beats_duplicate():
    accounts = (account(), account(available=-1))
    assert bad(accounts) == (1, "available")


def test_bad_account_before_duplicate_of_later():
    accounts = (account(), account(pan=OTHER_PAN, status="q"), account())
    assert bad(accounts) == (1, "status")


def test_accounts_validated_before_any_state():
    with pytest.raises(InvalidAccountError):
        Authorizer((account(), 5))
