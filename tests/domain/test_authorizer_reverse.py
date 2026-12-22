"""Pruebas del reverso 0400/0410 del autorizador (spec 903)."""

import pytest

from iso8583sim.domain.authorizer import Account, Authorizer, InvalidRequestError
from iso8583sim.features.codec import CodecError, Message, decode, encode

PAN = "4111111111111111"
OTHER_PAN = "5500000000000004"
AVAILABLE = 90000
LIMIT = 30000
AMOUNT = 12345
COPIED = (2, 3, 4, 7, 11, 12, 13, 32, 37, 41, 42, 49)


def account(pan=PAN, available=AVAILABLE):
    return Account(
        pan=pan,
        status="active",
        currency="840",
        available=available,
        ecom_enabled=True,
        atm_daily_limit=LIMIT,
    )


def new_auth():
    return Authorizer((account(), account(OTHER_PAN)))


def original(pan=PAN, kind="00", amount=AMOUNT, stan="777777", moment="0615101010", date="0615", inst="12345678901"):
    fields = {
        2: pan,
        3: kind + "0000",
        4: f"{amount:012d}",
        7: moment,
        11: stan,
        12: "101010",
        13: date,
        18: "5411",
        22: "051",
        25: "00",
        32: inst,
        37: "000000000001",
        41: "TERM0001",
        42: "MERCHANT0000001",
        49: "840",
    }
    return Message("0200", dict(sorted(fields.items())))


def link(orig, **overrides):
    f = orig.fields
    parts = {
        "mti": orig.mti,
        "stan": f[11],
        "moment": f[7],
        "inst": f[32].rjust(11, "0"),
        "tail": "0" * 11,
    }
    parts.update(overrides)
    return parts["mti"] + parts["stan"] + parts["moment"] + parts["inst"] + parts["tail"]


def reversal(orig, de90=None, extra=None):
    f = orig.fields
    fields = {n: f[n] for n in COPIED}
    fields[7] = "0615101110"
    fields[11] = "888888"
    fields[12] = "101110"
    fields[90] = de90 if de90 is not None else link(orig)
    fields.update(extra or {})
    return Message("0400", dict(sorted(fields.items())))


def state(auth):
    return (
        auth.available(PAN),
        auth.available(OTHER_PAN),
        auth.atm_used(PAN, "0615"),
        auth.atm_used(OTHER_PAN, "0615"),
    )


def test_purchase_reversed_restores_available_and_builds_0410():
    auth = new_auth()
    orig = original()
    assert auth.authorize(orig).fields[39] == "00"
    assert auth.available(PAN) == AVAILABLE - AMOUNT
    req = reversal(orig)
    resp = auth.reverse(req)
    assert auth.available(PAN) == AVAILABLE
    assert resp.mti == "0410"
    expected = {n: req.fields[n] for n in (*COPIED, 90)}
    expected[39] = "00"
    assert resp.fields == dict(sorted(expected.items()))
    assert list(resp.fields) == sorted(resp.fields)
    assert len(resp.fields) == 14
    assert decode(encode(resp)) == resp


def test_purchase_reversal_does_not_touch_atm_or_other_account():
    auth = new_auth()
    orig = original()
    auth.authorize(orig)
    before = state(auth)
    auth.reverse(reversal(orig))
    after = state(auth)
    assert after[0] == before[0] + AMOUNT
    assert after[1:] == before[1:]
    assert auth.atm_used(PAN, "0615") == 0


def test_atm_reversal_restores_atm_used_and_allows_limit():
    auth = new_auth()
    orig = original(kind="01", amount=20000)
    assert auth.authorize(orig).fields[39] == "00"
    assert auth.atm_used(PAN, "0615") == 20000
    assert auth.authorize(original(kind="01", amount=LIMIT, stan="111111", moment="0615101011")).fields[39] == "61"
    auth.reverse(reversal(orig))
    assert auth.atm_used(PAN, "0615") == 0
    assert auth.available(PAN) == AVAILABLE
    again = original(kind="01", amount=LIMIT, stan="111112", moment="0615101012")
    assert auth.authorize(again).fields[39] == "00"
    assert auth.atm_used(PAN, "0615") == LIMIT


def test_atm_reversal_uses_original_date_not_reversal_date():
    auth = new_auth()
    orig = original(kind="01", amount=5000, date="0614")
    auth.authorize(orig)
    other_day = original(kind="01", amount=7000, date="0615", stan="222222", moment="0615101013")
    auth.authorize(other_day)
    auth.reverse(reversal(orig, extra={13: "0616"}))
    assert auth.atm_used(PAN, "0614") == 0
    assert auth.atm_used(PAN, "0615") == 7000
    assert auth.atm_used(PAN, "0616") == 0


def test_atm_reversal_only_affects_its_own_pan():
    auth = new_auth()
    a = original(kind="01", amount=4000)
    b = original(pan=OTHER_PAN, kind="01", amount=6000, stan="333333", moment="0615101014")
    auth.authorize(a)
    auth.authorize(b)
    auth.reverse(reversal(a))
    assert auth.atm_used(PAN, "0615") == 0
    assert auth.atm_used(OTHER_PAN, "0615") == 6000
    assert auth.available(OTHER_PAN) == AVAILABLE - 6000


def test_second_reversal_changes_nothing_and_answers_00():
    auth = new_auth()
    orig = original(kind="01")
    auth.authorize(orig)
    assert auth.reverse(reversal(orig)).fields[39] == "00"
    before = state(auth)
    resp = auth.reverse(reversal(orig, extra={11: "999999"}))
    assert resp.fields[39] == "00"
    assert state(auth) == before
    assert auth.available(PAN) == AVAILABLE


def test_reversal_of_declined_original_answers_00_without_effect():
    auth = new_auth()
    orig = original(amount=AVAILABLE + 1)
    assert auth.authorize(orig).fields[39] == "51"
    before = state(auth)
    resp = auth.reverse(reversal(orig))
    assert resp.fields[39] == "00"
    assert state(auth) == before
    assert auth.available(PAN) == AVAILABLE


def test_declined_atm_reversal_does_not_reduce_atm_used():
    auth = new_auth()
    first = original(kind="01", amount=20000)
    auth.authorize(first)
    denied = original(kind="01", amount=20000, stan="444444", moment="0615101015")
    assert auth.authorize(denied).fields[39] == "61"
    auth.reverse(reversal(denied))
    assert auth.atm_used(PAN, "0615") == 20000
    assert auth.available(PAN) == AVAILABLE - 20000


def test_unknown_original_answers_25_without_change():
    auth = new_auth()
    resp = auth.reverse(reversal(original()))
    assert resp.fields[39] == "25"
    assert resp.fields[90] == link(original())
    assert state(auth) == (AVAILABLE, AVAILABLE, 0, 0)
    assert decode(encode(resp)) == resp


@pytest.mark.parametrize(
    "override",
    [
        {"stan": "777778"},
        {"moment": "0615101011"},
        {"inst": "12345678902"},
        {"mti": "0400"},
        {"tail": "00000000001"},
    ],
    ids=["stan", "de7", "de32", "mti", "relleno"],
)
def test_de90_differing_in_one_part_is_not_found(override):
    auth = new_auth()
    orig = original()
    auth.authorize(orig)
    before = state(auth)
    resp = auth.reverse(reversal(orig, de90=link(orig, **override)))
    assert resp.fields[39] == "25"
    assert state(auth) == before
    assert auth.reverse(reversal(orig)).fields[39] == "00"
    assert auth.available(PAN) == AVAILABLE


def test_short_de32_is_left_padded_in_key():
    auth = new_auth()
    orig = original(inst="123456")
    auth.authorize(orig)
    assert link(orig)[-22:-11] == "00000123456"
    resp = auth.reverse(reversal(orig))
    assert resp.fields[39] == "00"
    assert resp.fields[32] == "123456"
    assert auth.available(PAN) == AVAILABLE


def test_short_de32_unpadded_key_is_not_found():
    auth = new_auth()
    orig = original(inst="123456")
    auth.authorize(orig)
    wrong = link(orig, inst="123456")[:42].ljust(42, "0")
    assert auth.reverse(reversal(orig, de90=wrong)).fields[39] == "25"
    assert auth.available(PAN) == AVAILABLE - AMOUNT


def test_originals_are_told_apart_by_key():
    auth = new_auth()
    a = original(stan="100001", moment="0615100001")
    b = original(stan="100002", moment="0615100002", amount=100)
    auth.authorize(a)
    auth.authorize(b)
    auth.reverse(reversal(b))
    assert auth.available(PAN) == AVAILABLE - AMOUNT
    auth.reverse(reversal(a))
    assert auth.available(PAN) == AVAILABLE


def test_reversal_does_not_advance_approval_counter():
    auth = new_auth()
    orig = original()
    assert auth.authorize(orig).fields[38] == "000001"
    resp = auth.reverse(reversal(orig))
    assert 38 not in resp.fields
    auth.reverse(reversal(original(stan="000001"), de90="1" * 42))
    nxt = auth.authorize(original(stan="555555", moment="0615101016"))
    assert nxt.fields[38] == "000002"


def test_decided_original_is_remembered_even_if_denied_by_counter_unchanged():
    auth = new_auth()
    denied = original(amount=AVAILABLE + 1)
    assert 38 not in auth.authorize(denied).fields
    auth.reverse(reversal(denied))
    assert auth.authorize(original(stan="666666", moment="0615101017")).fields[38] == "000001"


def test_request_not_modified():
    auth = new_auth()
    orig = original()
    auth.authorize(orig)
    req = reversal(orig)
    snapshot = (req.mti, dict(req.fields))
    auth.reverse(req)
    assert (req.mti, req.fields) == snapshot


def bad_requests():
    orig = original()
    ok = reversal(orig)
    resp_fields = dict(ok.fields)
    resp_fields[39] = "00"
    no_90 = {n: v for n, v in ok.fields.items() if n != 90}
    return {
        "no-message": "0400",
        "none": None,
        "0200": orig,
        "0410": Message("0410", dict(sorted(resp_fields.items()))),
        "sin-de90": Message("0400", no_90),
        "de90-corto": Message("0400", {**ok.fields, 90: "1" * 41}),
    }


@pytest.mark.parametrize("name", list(bad_requests()))
def test_invalid_requests_raise_invalid_request_error(name):
    auth = new_auth()
    orig = original()
    auth.authorize(orig)
    before = state(auth)
    with pytest.raises(InvalidRequestError) as info:
        auth.reverse(bad_requests()[name])
    assert not isinstance(info.value, CodecError)
    assert state(auth) == before
    assert auth.reverse(reversal(orig)).fields[39] == "00"
    assert auth.available(PAN) == AVAILABLE
    assert auth.authorize(original(stan="999999", moment="0615101018")).fields[38] == "000002"


def test_0410_valid_for_codec_is_rejected_and_message_subclass_checked():
    class Sub(Message):
        pass

    ok = reversal(original())
    with pytest.raises(InvalidRequestError):
        new_auth().reverse(Sub(ok.mti, ok.fields))


def test_unknown_de90_with_bad_field_still_validates_with_codec():
    ok = reversal(original())
    bad = Message("0400", {**ok.fields, 4: "12"})
    with pytest.raises(InvalidRequestError):
        new_auth().reverse(bad)


def test_optional_fields_of_0400_are_not_copied():
    orig = original()
    auth = new_auth()
    auth.authorize(orig)
    req = reversal(orig, extra={18: "5411", 22: "051", 25: "00"})
    resp = auth.reverse(req)
    assert set(resp.fields) == {*COPIED, 39, 90}
