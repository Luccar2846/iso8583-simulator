"""Pruebas del reverso 0400/0410 del autorizador (spec 904)."""

import pytest

from iso8583sim.domain.authorizer import Account, Authorizer, InvalidRequestError
from iso8583sim.features.codec import CodecError, Message, decode, encode

PAN = "4111111111111111"
OTHER_PAN = "5500000000000004"
AVAILABLE = 90000
LIMIT = 30000
AMOUNT = 12345
DE32 = "12345678901"
COPIED = (2, 3, 4, 7, 11, 12, 13, 32, 37, 41, 42, 49)


def account(pan=PAN, available=AVAILABLE):
    return Account(pan, "active", "840", available, True, LIMIT)


def make(*accounts):
    return Authorizer(accounts or (account(),))


def purchase(pan=PAN, kind="00", amount=AMOUNT, stan="777777", date="0615", de32=DE32, de7="0615101010"):
    fields = {
        2: pan, 3: kind + "0000", 4: f"{amount:012d}", 7: de7, 11: stan, 12: "101010",
        13: date, 18: "5411", 22: "051", 25: "00", 32: de32, 37: "000000000001",
        41: "TERM0001", 42: "MERCHANT0000001", 49: "840",
    }  # fmt: skip
    return Message("0200", dict(sorted(fields.items())))


def link(req):
    f = req.fields
    return f"0200{f[11]}{f[7]}{f[32].rjust(11, '0')}00000000000"


def reversal_of(req, de90=None, extra=None):
    f = req.fields
    fields = {n: f[n] for n in COPIED}
    fields[90] = link(req) if de90 is None else de90
    fields.update(extra or {})
    return Message("0400", dict(sorted(fields.items())))


def test_purchase_reversed_restores_available_and_builds_0410():
    auth = make()
    req = purchase()
    assert auth.authorize(req).fields[39] == "00"
    assert auth.available(PAN) == AVAILABLE - AMOUNT
    rev = reversal_of(req)
    resp = auth.reverse(rev)
    assert auth.available(PAN) == AVAILABLE
    assert resp.mti == "0410"
    assert list(resp.fields) == sorted([*COPIED, 39, 90])
    assert resp.fields == {**rev.fields, 39: "00"}
    assert decode(encode(resp)) == resp


def test_atm_reversed_restores_used_and_allows_limit_again():
    auth = make()
    req = purchase(kind="01", amount=LIMIT)
    assert auth.authorize(req).fields[39] == "00"
    assert auth.atm_used(PAN, "0615") == LIMIT
    assert auth.reverse(reversal_of(req)).fields[39] == "00"
    assert auth.atm_used(PAN, "0615") == 0
    assert auth.available(PAN) == AVAILABLE
    again = purchase(kind="01", amount=LIMIT, stan="888888", de7="0615101011")
    assert auth.authorize(again).fields[39] == "00"
    assert auth.atm_used(PAN, "0615") == LIMIT


def test_atm_reversal_uses_original_date_not_reversal_date():
    auth = make()
    req = purchase(kind="01", date="0615")
    auth.authorize(req)
    other = purchase(kind="01", date="0616", stan="888888", amount=1000)
    auth.authorize(other)
    rev = reversal_of(req, extra={13: "0616"})
    auth.reverse(rev)
    assert auth.atm_used(PAN, "0615") == 0
    assert auth.atm_used(PAN, "0616") == 1000


def test_purchase_reversal_does_not_touch_atm_nor_other_accounts():
    auth = make(account(), account(OTHER_PAN, 50000))
    atm = purchase(kind="01", amount=1000, stan="111111", de7="0615101011")
    auth.authorize(atm)
    req = purchase()
    auth.authorize(req)
    other = purchase(pan=OTHER_PAN, stan="222222", de7="0615101012")
    auth.authorize(other)
    auth.reverse(reversal_of(req))
    assert auth.atm_used(PAN, "0615") == 1000
    assert auth.atm_used(OTHER_PAN, "0615") == 0
    assert auth.available(PAN) == AVAILABLE - 1000
    assert auth.available(OTHER_PAN) == 50000 - AMOUNT


def test_second_reversal_does_nothing_and_answers_00():
    auth = make()
    req = purchase()
    auth.authorize(req)
    rev = reversal_of(req)
    auth.reverse(rev)
    assert auth.reverse(rev).fields[39] == "00"
    assert auth.available(PAN) == AVAILABLE


def test_declined_original_reversal_answers_00_without_effect():
    auth = make()
    req = purchase(amount=AVAILABLE + 1)
    assert auth.authorize(req).fields[39] == "51"
    assert auth.reverse(reversal_of(req)).fields[39] == "00"
    assert auth.available(PAN) == AVAILABLE
    ok = purchase(stan="888888", de7="0615101011")
    auth.authorize(ok)
    assert auth.available(PAN) == AVAILABLE - AMOUNT


def test_declined_atm_original_does_not_change_used():
    auth = make()
    req = purchase(kind="01", amount=LIMIT + 1)
    assert auth.authorize(req).fields[39] == "61"
    auth.reverse(reversal_of(req))
    assert auth.atm_used(PAN, "0615") == 0


def _state(auth):
    return auth.available(PAN), auth.atm_used(PAN, "0615")


@pytest.mark.parametrize(
    "mutate",
    [
        lambda k: k[:4] + "777778" + k[10:],
        lambda k: k[:10] + "0615101011" + k[20:],
        lambda k: k[:20] + "12345678902" + k[31:],
        lambda k: "0220" + k[4:],
        lambda k: k[:31] + "00000000001",
        lambda k: "0400" + k[4:],
    ],
    ids=["stan", "de7", "de32", "mti", "relleno", "mti-0400"],
)
def test_unknown_key_answers_25_without_change(mutate):
    auth = make()
    req = purchase()
    auth.authorize(req)
    before = _state(auth)
    resp = auth.reverse(reversal_of(req, de90=mutate(link(req))))
    assert resp.fields[39] == "25"
    assert resp.mti == "0410"
    assert _state(auth) == before


def test_reversal_without_any_authorize_answers_25():
    auth = make()
    req = purchase()
    resp = auth.reverse(reversal_of(req))
    assert resp.fields[39] == "25"
    assert resp.fields[90] == link(req)
    assert auth.available(PAN) == AVAILABLE


def test_short_de32_is_left_padded_in_key():
    auth = make()
    req = purchase(de32="123456")
    auth.authorize(req)
    assert link(req)[20:31] == "00000123456"
    resp = auth.reverse(reversal_of(req))
    assert resp.fields[39] == "00"
    assert auth.available(PAN) == AVAILABLE
    assert resp.fields[32] == "123456"


def test_de32_padding_is_on_the_left_not_the_right():
    auth = make()
    req = purchase(de32="123456")
    auth.authorize(req)
    wrong = link(req)[:20] + "12345600000" + link(req)[31:]
    assert auth.reverse(reversal_of(req, de90=wrong)).fields[39] == "25"
    assert auth.available(PAN) == AVAILABLE - AMOUNT


def test_reversal_does_not_advance_approvals_counter():
    auth = make()
    req = purchase()
    assert auth.authorize(req).fields[38] == "000001"
    resp = auth.reverse(reversal_of(req))
    assert 38 not in resp.fields
    nxt = purchase(stan="888888", de7="0615101011")
    assert auth.authorize(nxt).fields[38] == "000002"
    auth.reverse(reversal_of(req, de90="0" * 42))
    third = purchase(stan="999999", de7="0615101012")
    assert auth.authorize(third).fields[38] == "000003"


def test_response_keeps_de90_and_ignores_optional_fields():
    auth = make()
    req = purchase()
    auth.authorize(req)
    rev = reversal_of(req, extra={18: "5411", 22: "051", 25: "00"})
    resp = auth.reverse(rev)
    assert resp.fields[90] == rev.fields[90]
    assert set(resp.fields) == {*COPIED, 39, 90}


def test_request_is_not_modified():
    auth = make()
    req = purchase()
    auth.authorize(req)
    rev = reversal_of(req)
    snapshot = (rev.mti, dict(rev.fields))
    auth.reverse(rev)
    assert (rev.mti, dict(rev.fields)) == snapshot


def _valid_0410(req):
    return Message("0410", {**reversal_of(req).fields, 39: "00"})


def _bad_requests(req):
    rev = reversal_of(req)
    no90 = {k: v for k, v in rev.fields.items() if k != 90}
    return {
        "str": "0400",
        "none": None,
        "0200": req,
        "0410": _valid_0410(req),
        "sin-90": Message("0400", no90),
        "campo-invalido": Message("0400", {**rev.fields, 4: "abc"}),
    }


@pytest.mark.parametrize("name", ["str", "none", "0200", "0410", "sin-90", "campo-invalido"])
def test_invalid_requests_raise_invalid_request_error_without_change(name):
    auth = make()
    req = purchase()
    auth.authorize(req)
    before = _state(auth)
    bad = _bad_requests(req)[name]
    with pytest.raises(InvalidRequestError) as info:
        auth.reverse(bad)
    assert not isinstance(info.value, CodecError)
    assert _state(auth) == before
    # el estado no cambió: el reverso válido todavía deshace la original
    auth.reverse(reversal_of(req))
    assert auth.available(PAN) == AVAILABLE
    nxt = purchase(stan="888888", de7="0615101011")
    assert auth.authorize(nxt).fields[38] == "000002"


def test_message_subclass_is_rejected():
    class Sub(Message):
        pass

    auth = make()
    req = purchase()
    rev = reversal_of(req)
    with pytest.raises(InvalidRequestError):
        auth.reverse(Sub(rev.mti, rev.fields))


def test_authorize_still_rejects_0400():
    auth = make()
    with pytest.raises(InvalidRequestError):
        auth.authorize(reversal_of(purchase()))
