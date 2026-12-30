"""Mensajes ISO 8583 de las recargas: lectura de campos, respuesta, errores en orden y DN oculto (spec 035)."""

import copy
import dataclasses
import traceback

import pytest

from iso8583sim.domain.recharge_messages import RechargeAnswer, RechargeRequestError, RechargeResponder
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
from iso8583sim.features.codec import Message, encode
from iso8583sim.features.generation import InvalidParameterError
from iso8583sim.shared import Iso8583SimError

DN = "0000000001"
OTHER = "0000000002"
CODES = dict(NEUTRAL_CODES)
RESPONSE_FIELDS = {2, 3, 4, 7, 11, 12, 13, 32, 37, 41, 42, 49}


def catalog(balance: int = 100) -> Catalog:
    return Catalog(
        subscribers=(Subscriber(DN, balance), Subscriber(OTHER, 500)),
        packages=(Package("P1", 50), Package("P2", 100)),
        recharge_amounts=(50, 100, 500),
        blocked_merchants=("BAD",),
    )


def responder(balance: int = 100) -> RechargeResponder:
    return RechargeResponder(catalog(balance))


def recharge_fields(**changes: str) -> dict[int, str]:
    """Campos de un 0200 de recarga; las claves de ``changes`` son ``de2``, ``de3``..."""
    fields = {
        2: DN,
        3: "210000",
        4: "000000000100",
        7: "0102030405",
        11: "000001",
        12: "030405",
        13: "0102",
        18: "5999",
        22: "012",
        25: "00",
        32: "00000000001",
        37: "000000000001",
        41: "TERM0001",
        42: "M1".ljust(15),
        49: "840",
    }
    for key, value in changes.items():
        fields[int(key[2:])] = value
    return fields


def package_fields(**changes: str) -> dict[int, str]:
    base = {"de3": "000000", "de4": "000000000050", "de48": "P1"}
    base.update(changes)
    return recharge_fields(**base)


def purchase(fields: dict[int, str] | None = None) -> Message:
    return Message("0200", dict(sorted((fields or recharge_fields()).items())))


def reversal(original: dict[int, str], mti: str = "0400", link: str | None = None, **changes: str) -> Message:
    """Reverso con tiempos y traza propios, distintos de los de la original."""
    own = {key: value for key, value in original.items() if key not in (48,)}
    own.update({7: "0102040000", 11: "000050", 12: "040000", 13: "0103"})
    own[90] = link if link is not None else f"0200{original[11]}{original[7]}" + "0" * 22
    for key, value in changes.items():
        own[int(key[2:])] = value
    return Message(mti, dict(sorted(own.items())))


def cause_of(resp: RechargeResponder, message: Message) -> Cause:
    return resp.respond(message).cause


# ---------------------------------------------------------------- respuesta


def test_purchase_response_has_exactly_the_copied_fields_plus_39_and_38() -> None:
    request = purchase()
    answer = responder().respond(request)
    assert answer.cause is Cause.APPROVED
    assert answer.response.mti == "0210"
    assert set(answer.response.fields) == RESPONSE_FIELDS | {38, 39}
    assert list(answer.response.fields) == sorted(answer.response.fields)
    for number in RESPONSE_FIELDS:
        assert answer.response.fields[number] == request.fields[number]
    assert answer.response.fields[39] == "00"
    assert answer.response.fields[38] == "000001"
    encode(answer.response)


def test_rejected_purchase_has_no_de38_and_its_code() -> None:
    answer = responder().respond(purchase(recharge_fields(de4="000000000999")))
    assert answer.cause is Cause.INVALID_AMOUNT
    assert set(answer.response.fields) == RESPONSE_FIELDS | {39}
    assert answer.response.fields[39] == CODES[Cause.INVALID_AMOUNT]
    encode(answer.response)


def test_package_response_with_de48_does_not_copy_it() -> None:
    answer = responder().respond(purchase(package_fields()))
    assert answer.cause is Cause.APPROVED
    assert 48 not in answer.response.fields
    assert set(answer.response.fields) == RESPONSE_FIELDS | {38, 39}


@pytest.mark.parametrize(("mti", "response_mti"), [("0400", "0410"), ("0401", "0411")])
def test_reversal_response_copies_every_field_and_adds_39(mti: str, response_mti: str) -> None:
    resp = responder()
    original = recharge_fields()
    resp.respond(purchase(original))
    request = reversal(original, mti)
    answer = resp.respond(request)
    assert answer.cause is Cause.APPROVED
    assert answer.response.mti == response_mti
    assert set(answer.response.fields) == set(request.fields) | {39}
    assert {18, 22, 25, 90} <= set(answer.response.fields)
    assert list(answer.response.fields) == sorted(answer.response.fields)
    for number, value in request.fields.items():
        assert answer.response.fields[number] == value
    assert answer.response.fields[39] == "00"
    assert 38 not in answer.response.fields
    encode(answer.response)


def test_rejected_reversal_carries_its_code() -> None:
    answer = responder().respond(reversal(recharge_fields()))
    assert answer.cause is Cause.REVERSAL_MISMATCH
    assert answer.response.fields[39] == CODES[Cause.REVERSAL_MISMATCH]


def test_request_is_not_modified_and_response_does_not_share_its_dict() -> None:
    resp = responder()
    original = recharge_fields()
    first = purchase(original)
    before = copy.deepcopy(first)
    answer = resp.respond(first)
    assert first == before
    answer.response.fields[2] = "changed"
    assert first == before
    back = reversal(original)
    before_back = copy.deepcopy(back)
    answer_back = resp.respond(back)
    assert back == before_back
    answer_back.response.fields[2] = "changed"
    assert back == before_back


def test_answer_is_frozen_and_ordered() -> None:
    answer = responder().respond(purchase())
    assert [f.name for f in dataclasses.fields(RechargeAnswer)] == ["response", "cause"]
    assert RechargeAnswer.__dataclass_params__.frozen
    with pytest.raises(dataclasses.FrozenInstanceError):
        answer.cause = Cause.INVALID_DN


def test_answer_repr_hides_the_response() -> None:
    answer = responder().respond(purchase())
    text = repr(answer)
    assert DN not in text
    assert "response" not in text
    assert "approved" in text.lower()


# --------------------------------------------------------------- constructor


def test_custom_codes_are_used_and_a_later_change_does_not_affect() -> None:
    codes = dict(CODES)
    codes[Cause.INVALID_DN] = "ZZ"
    resp = RechargeResponder(catalog(), codes)
    codes[Cause.INVALID_DN] = "YY"
    answer = resp.respond(purchase(recharge_fields(de2=OTHER[:-1] + "9")))
    assert answer.cause is Cause.INVALID_DN
    assert answer.response.fields[39] == "ZZ"


def test_catalog_is_validated_before_codes() -> None:
    with pytest.raises(InvalidParameterError) as caught:
        RechargeResponder("no es un catálogo", {})
    assert caught.value.parameter == "catalog"


def test_codes_are_validated() -> None:
    with pytest.raises(InvalidParameterError) as caught:
        RechargeResponder(catalog(), {})
    assert caught.value.parameter == "codes"
    bad = dict(CODES)
    bad[Cause.APPROVED] = "01"
    with pytest.raises(InvalidParameterError):
        RechargeResponder(catalog(), bad)


def test_each_responder_has_its_own_state() -> None:
    first, second = responder(), responder()
    assert first.respond(purchase()).response.fields[38] == "000001"
    assert second.respond(purchase()).response.fields[38] == "000001"
    assert first.respond(purchase()).response.fields[38] == "000002"


# ---------------------------------------------------------------- DE 38


def test_de38_counts_only_approved_purchases() -> None:
    resp = responder(1000)
    assert resp.respond(purchase()).response.fields[38] == "000001"
    rejected = resp.respond(purchase(recharge_fields(de4="000000000999")))
    assert 38 not in rejected.response.fields
    assert resp.respond(purchase(package_fields(de11="000002"))).response.fields[38] == "000002"
    forced = resp.respond(purchase(), Cause.PLATFORM_UNAVAILABLE)
    assert 38 not in forced.response.fields
    back = resp.respond(reversal(recharge_fields()))
    assert back.cause is Cause.APPROVED
    assert 38 not in back.response.fields
    assert resp.respond(purchase(recharge_fields(de11="000003"))).response.fields[38] == "000003"


def test_de38_does_not_advance_with_errors() -> None:
    resp = responder()
    with pytest.raises(RechargeRequestError):
        resp.respond(purchase(recharge_fields(de3="310000")))
    with pytest.raises(InvalidParameterError):
        resp.respond(purchase(), fault=Cause.INVALID_DN)
    assert resp.respond(purchase()).response.fields[38] == "000001"


# ------------------------------------------------------------ lectura de DE


@pytest.mark.parametrize("de3", ["210000", "219999", "210123"])
def test_de3_recharge_uses_only_the_first_two_digits(de3: str) -> None:
    # una recarga con DE 48 desconocido igual se aprueba: DE 48 no cuenta
    fields = recharge_fields(de3=de3, de48="ZZ")
    assert cause_of(responder(), purchase(fields)) is Cause.APPROVED


@pytest.mark.parametrize("de3", ["000000", "009999", "001234"])
def test_de3_package_uses_only_the_first_two_digits(de3: str) -> None:
    assert cause_of(responder(), purchase(package_fields(de3=de3))) is Cause.APPROVED


def test_de3_decides_the_kind_even_when_the_amount_would_fit_the_other() -> None:
    # 50 es precio de P1 y monto de recarga: el tipo lo da DE 3
    assert cause_of(responder(), purchase(package_fields(de3="000000", de48="P1"))) is Cause.APPROVED
    assert cause_of(responder(), purchase(recharge_fields(de3="210000", de4="000000000050"))) is Cause.APPROVED
    assert cause_of(responder(), purchase(recharge_fields(de3="000000", de4="000000000100"))) is Cause.INVALID_PACKAGE


def test_de2_is_the_dn() -> None:
    assert cause_of(responder(), purchase(recharge_fields(de2="9999999999"))) is Cause.INVALID_DN
    assert cause_of(responder(), purchase(recharge_fields(de2=OTHER))) is Cause.APPROVED


def test_de4_is_the_amount() -> None:
    assert cause_of(responder(), purchase(recharge_fields(de4="000000000500"))) is Cause.APPROVED
    assert cause_of(responder(), purchase(recharge_fields(de4="000000000101"))) is Cause.INVALID_AMOUNT
    assert cause_of(responder(), purchase(package_fields(de4="000000000051"))) is Cause.INVALID_AMOUNT
    # la lectura es decimal y de 12 dígitos
    assert cause_of(responder(), purchase(recharge_fields(de4="000000010000"))) is Cause.INVALID_AMOUNT


def test_de42_trailing_spaces_are_removed() -> None:
    blocked = recharge_fields(de42="BAD".ljust(15))
    assert cause_of(responder(), purchase(blocked)) is Cause.MERCHANT_BLOCKED


def test_de42_leading_spaces_are_kept() -> None:
    assert cause_of(responder(), purchase(recharge_fields(de42=" BAD".ljust(15)))) is Cause.APPROVED
    assert cause_of(responder(), purchase(recharge_fields(de42="BAD" + "X" * 12))) is Cause.APPROVED


def test_de42_leading_spaces_count_when_matching_a_reversal() -> None:
    resp = responder()
    original = recharge_fields(de42=" M1".ljust(15))
    assert cause_of(resp, purchase(original)) is Cause.APPROVED
    assert cause_of(resp, reversal(original, de42="M1".ljust(15))) is Cause.REVERSAL_MISMATCH
    assert cause_of(resp, reversal(original)) is Cause.APPROVED


def test_de48_is_kept_as_is() -> None:
    assert cause_of(responder(), purchase(package_fields(de48="P1"))) is Cause.APPROVED
    assert cause_of(responder(), purchase(package_fields(de48="P1 "))) is Cause.INVALID_PACKAGE
    assert cause_of(responder(), purchase(package_fields(de48=" P1"))) is Cause.INVALID_PACKAGE
    assert cause_of(responder(), purchase(package_fields(de48="P2", de4="000000000100"))) is Cause.APPROVED


def test_package_without_de48_is_invalid_package() -> None:
    fields = package_fields()
    del fields[48]
    assert cause_of(responder(), purchase(fields)) is Cause.INVALID_PACKAGE


def test_recharge_without_de48_is_fine() -> None:
    assert 48 not in recharge_fields()
    assert cause_of(responder(), purchase()) is Cause.APPROVED


@pytest.mark.parametrize(
    "changes",
    [
        {"de7": "1301030405"},
        {"de7": "0102246000"},
        {"de12": "250000"},
        {"de12": "006000"},
        {"de13": "1301"},
        {"de13": "0230"},
    ],
)
def test_each_time_field_alone_makes_the_purchase_invalid(changes: dict[str, str]) -> None:
    assert cause_of(responder(), purchase(recharge_fields(**changes))) is Cause.INVALID_DATETIME


def test_de7_and_de12_and_de13_are_read_separately() -> None:
    # solo DE 7 inválido con DE 12 y 13 válidos, y al revés
    assert cause_of(responder(), purchase(recharge_fields(de7="0231030405"))) is Cause.INVALID_DATETIME
    assert cause_of(responder(), purchase(recharge_fields(de12="235959", de13="0229"))) is Cause.APPROVED


def test_de11_is_the_trace_of_the_purchase() -> None:
    resp = responder()
    original = recharge_fields(de11="000777")
    assert cause_of(resp, purchase(original)) is Cause.APPROVED
    assert cause_of(resp, reversal(original)) is Cause.APPROVED
    other = recharge_fields(de11="000778")
    assert cause_of(resp, reversal(other)) is Cause.REVERSAL_MISMATCH


# -------------------------------------------------------------- reversos


def approved_pair() -> tuple[RechargeResponder, dict[int, str]]:
    resp = responder()
    original = recharge_fields()
    assert cause_of(resp, purchase(original)) is Cause.APPROVED
    return resp, original


@pytest.mark.parametrize("mti", ["0400", "0401"])
def test_reversal_uses_its_own_times_and_the_original_trace_and_time(mti: str) -> None:
    resp, original = approved_pair()
    request = reversal(original, mti)
    # la traza, la hora de transmisión, la local y la fecha del reverso difieren de las de la original
    assert request.fields[11] != original[11]
    assert request.fields[7] != original[7]
    assert cause_of(resp, request) is Cause.APPROVED


def test_reversal_de11_is_not_the_original_trace() -> None:
    resp, original = approved_pair()
    wrong = f"0200000099{original[7]}" + "0" * 22
    assert cause_of(resp, reversal(original, link=wrong, de11=original[11])) is Cause.REVERSAL_MISMATCH


def test_reversal_de7_is_not_the_original_time() -> None:
    resp, original = approved_pair()
    wrong = f"0200{original[11]}0102030406" + "0" * 22
    assert cause_of(resp, reversal(original, link=wrong, de7=original[7])) is Cause.REVERSAL_MISMATCH


def test_reversal_original_time_comes_from_positions_11_to_20() -> None:
    resp, original = approved_pair()
    # un 0102030405 corrido una posición no coincide
    shifted = f"0200{original[11]}" + original[7][1:] + "0" + "0" * 22
    assert cause_of(resp, reversal(original, link=shifted)) is Cause.REVERSAL_MISMATCH
    assert cause_of(resp, reversal(original)) is Cause.APPROVED


def test_reversal_original_trace_comes_from_positions_5_to_10() -> None:
    resp, original = approved_pair()
    shifted = "0200" + "9" + original[11][:5] + original[7] + "0" * 22
    assert cause_of(resp, reversal(original, link=shifted)) is Cause.REVERSAL_MISMATCH


def test_reversal_de90_mti_must_be_0200() -> None:
    resp, original = approved_pair()
    for mti in ("0400", "0210", "0401", "0000"):
        link = f"{mti}{original[11]}{original[7]}" + "0" * 22
        assert cause_of(resp, reversal(original, link=link)) is Cause.REVERSAL_MISMATCH
    assert cause_of(resp, reversal(original)) is Cause.APPROVED


def test_reversal_de90_mti_mismatch_comes_after_the_datetime_rule() -> None:
    resp, original = approved_pair()
    link = f"0400{original[11]}{original[7]}" + "0" * 22
    assert cause_of(resp, reversal(original, link=link, de12="250000")) is Cause.INVALID_DATETIME


def test_reversal_de90_last_positions_are_not_compared() -> None:
    resp, original = approved_pair()
    link = f"0200{original[11]}{original[7]}" + "9" * 22
    assert cause_of(resp, reversal(original, link=link)) is Cause.APPROVED


@pytest.mark.parametrize(
    "changes",
    [{"de32": "00000000099"}, {"de37": "000000000099"}, {"de41": "OTHER001"}, {"de49": "978"}],
)
def test_reversal_does_not_compare_de32_37_41_49(changes: dict[str, str]) -> None:
    resp, original = approved_pair()
    assert cause_of(resp, reversal(original, **changes)) is Cause.APPROVED


@pytest.mark.parametrize(
    "changes",
    [
        {"de2": OTHER},
        {"de4": "000000000500"},
        {"de42": "M2".ljust(15)},
        {"de3": "000000"},
    ],
)
def test_reversal_compares_dn_amount_merchant_and_kind(changes: dict[str, str]) -> None:
    resp, original = approved_pair()
    assert cause_of(resp, reversal(original, **changes)) is Cause.REVERSAL_MISMATCH


def test_reversal_de3_uses_the_first_two_digits() -> None:
    resp, original = approved_pair()
    assert cause_of(resp, reversal(original, de3="219999")) is Cause.APPROVED


@pytest.mark.parametrize(
    "changes",
    [{"de7": "1301030405"}, {"de12": "250000"}, {"de13": "0230"}],
)
def test_each_time_field_alone_makes_the_reversal_invalid(changes: dict[str, str]) -> None:
    resp, original = approved_pair()
    assert cause_of(resp, reversal(original, **changes)) is Cause.INVALID_DATETIME


def test_reversal_twice_is_already_reversed_for_both_mtis() -> None:
    resp, original = approved_pair()
    assert cause_of(resp, reversal(original, "0400")) is Cause.APPROVED
    assert cause_of(resp, reversal(original, "0401")) is Cause.ALREADY_REVERSED
    assert cause_of(resp, reversal(original, "0400")) is Cause.ALREADY_REVERSED


def test_package_reversal_gives_the_money_back_and_ignores_de48() -> None:
    resp = responder(60)
    original = package_fields()
    assert cause_of(resp, purchase(original)) is Cause.APPROVED
    assert cause_of(resp, purchase(package_fields(de11="000002"))) is Cause.INSUFFICIENT_BALANCE
    assert cause_of(resp, reversal(original)) is Cause.APPROVED
    assert cause_of(resp, purchase(package_fields(de11="000003"))) is Cause.APPROVED


def test_recharge_reversal_with_spent_balance_is_insufficient() -> None:
    resp = responder(100)
    original = recharge_fields(de4="000000000500")
    assert cause_of(resp, purchase(original)) is Cause.APPROVED
    for index in range(5):
        spent = package_fields(de4="000000000100", de48="P2", de11=f"{index + 10:06d}")
        assert cause_of(resp, purchase(spent)) is Cause.APPROVED
    assert cause_of(resp, reversal(original)) is Cause.INSUFFICIENT_BALANCE
    # el rechazo no gasta la original: tras reponer el saldo, el reverso pasa
    assert cause_of(resp, purchase(recharge_fields(de4="000000000500", de11="000030"))) is Cause.APPROVED
    assert cause_of(resp, reversal(original)) is Cause.APPROVED


# --------------------------------------------------- reglas en orden (pares)


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        (recharge_fields(de7="1301030405", de42="BAD".ljust(15), de2="9999999999"), Cause.INVALID_DATETIME),
        (recharge_fields(de42="BAD".ljust(15), de2="9999999999"), Cause.MERCHANT_BLOCKED),
        (package_fields(de2="9999999999", de48="ZZ", de4="000000000999"), Cause.INVALID_DN),
        (package_fields(de48="ZZ", de4="000000000999"), Cause.INVALID_PACKAGE),
        (package_fields(de4="000000000999"), Cause.INVALID_AMOUNT),
        (package_fields(de48="P2", de4="000000000100"), Cause.APPROVED),
    ],
)
def test_purchase_rules_are_evaluated_in_order(fields: dict[int, str], expected: Cause) -> None:
    assert cause_of(responder(100), purchase(fields)) is expected


def test_amount_is_checked_before_balance() -> None:
    assert cause_of(responder(10), purchase(package_fields(de4="000000000999"))) is Cause.INVALID_AMOUNT
    assert cause_of(responder(10), purchase(package_fields())) is Cause.INSUFFICIENT_BALANCE


def test_reversal_rules_are_evaluated_in_order() -> None:
    resp = responder(100)
    original = recharge_fields(de4="000000000500")
    assert cause_of(resp, purchase(original)) is Cause.APPROVED
    # inválido por hora y sin original: gana la hora
    assert cause_of(resp, reversal(recharge_fields(de4="000000000100"), de13="0230")) is Cause.INVALID_DATETIME
    for index in range(5):
        spent = package_fields(de4="000000000100", de48="P2", de11=f"{index + 10:06d}")
        cause_of(resp, purchase(spent))
    # saldo gastado y ya reversada otra vez: primero «ya reversada» tras aprobar una
    assert cause_of(resp, reversal(original)) is Cause.INSUFFICIENT_BALANCE


def test_already_reversed_beats_insufficient_balance() -> None:
    resp = responder(1000)
    original = recharge_fields(de4="000000000500")
    cause_of(resp, purchase(original))
    assert cause_of(resp, reversal(original)) is Cause.APPROVED
    for index in range(10):
        cause_of(resp, purchase(package_fields(de4="000000000100", de48="P2", de11=f"{index + 10:06d}")))
    assert cause_of(resp, reversal(original)) is Cause.ALREADY_REVERSED


# ---------------------------------------------------------------- fallas


@pytest.mark.parametrize("fault", [Cause.PLATFORM_UNAVAILABLE, Cause.DATABASE_UNAVAILABLE])
def test_fault_wins_for_all_three_requests_and_moves_nothing(fault: Cause) -> None:
    resp, original = approved_pair()
    for request in (purchase(recharge_fields(de11="000009")), reversal(original, "0400"), reversal(original, "0401")):
        answer = resp.respond(request, fault)
        assert answer.cause is fault
        assert answer.response.fields[39] == CODES[fault]
        assert 38 not in answer.response.fields
    # nada se movió: el reverso aún se aprueba
    assert cause_of(resp, reversal(original)) is Cause.APPROVED


@pytest.mark.parametrize("mti", ["0200", "0400", "0401"])
def test_invalid_fault_is_an_invalid_parameter_error_for_every_mti(mti: str) -> None:
    resp, original = approved_pair()
    request = purchase(recharge_fields(de11="000009")) if mti == "0200" else reversal(original, mti)
    with pytest.raises(InvalidParameterError) as caught:
        resp.respond(request, Cause.INVALID_DN)
    assert caught.value.parameter == "fault"
    assert cause_of(resp, reversal(original)) is Cause.APPROVED


def test_request_errors_come_before_the_fault_check() -> None:
    with pytest.raises(RechargeRequestError):
        responder().respond("x", Cause.INVALID_DN)


# ---------------------------------------------------------------- errores


def raised(request: object) -> RechargeRequestError:
    with pytest.raises(RechargeRequestError) as caught:
        responder().respond(request)
    return caught.value


def test_error_class_hierarchy_and_signature() -> None:
    error = RechargeRequestError("m", 7)
    assert isinstance(error, Iso8583SimError)
    assert isinstance(error, ValueError)
    assert error.field == 7
    assert str(error) == "m"
    assert RechargeRequestError("m").field is None


@pytest.mark.parametrize("value", [None, "0200", 5, {2: DN}, b"0200"])
def test_row1_not_a_message(value: object) -> None:
    error = raised(value)
    assert (str(error), error.field) == ("la petición debe ser un Message", None)


def test_row2_codec_rejection_carries_the_codec_field() -> None:
    cases = [
        (purchase(recharge_fields(de2="12AB")), 2),
        (purchase(recharge_fields(de4="12")), 4),
        (purchase(recharge_fields(de49="84")), 49),
        (Message("0200", {key: value for key, value in recharge_fields().items() if key != 41}), 41),
        (Message("9999", recharge_fields()), None),
    ]
    for message, field in cases:
        error = raised(message)
        assert (str(error), error.field) == ("la petición no es válida para el códec", field)


@pytest.mark.parametrize("mti", ["0210", "0410", "0411"])
def test_row3_mti_not_a_request(mti: str) -> None:
    fields = recharge_fields()
    for number in (18, 22, 25):
        del fields[number]
    fields[39] = "00"
    if mti == "0210":
        fields[38] = "000001"
    else:
        fields[90] = "0" * 42
    error = raised(Message(mti, dict(sorted(fields.items()))))
    assert (str(error), error.field) == ("la petición debe ser 0200, 0400 o 0401", None)


@pytest.mark.parametrize("de3", ["200000", "220000", "010000", "310000", "990000", "500000"])
@pytest.mark.parametrize("mti", ["0200", "0400", "0401"])
def test_row4_de3_is_neither_recharge_nor_package(mti: str, de3: str) -> None:
    original = recharge_fields()
    message = purchase(recharge_fields(de3=de3)) if mti == "0200" else reversal(original, mti, de3=de3)
    error = raised(message)
    assert (str(error), error.field) == ("DE 3 no es de recarga ni de paquete", 3)


def test_rows_are_checked_in_order() -> None:
    # filas 1 y 2: un Message falso no pasa a la fila 2
    assert str(raised("x")) == "la petición debe ser un Message"
    # filas 2 y 3: MTI de respuesta con un campo malo -> fila 2
    bad = {2: "AB", 3: "210000"}
    assert str(raised(Message("0210", bad))) == "la petición no es válida para el códec"
    # filas 3 y 4: MTI de respuesta con DE 3 desconocido -> fila 3
    fields = recharge_fields(de3="310000")
    for number in (18, 22, 25):
        del fields[number]
    fields[39] = "00"
    fields[38] = "000001"
    assert str(raised(Message("0210", dict(sorted(fields.items()))))) == "la petición debe ser 0200, 0400 o 0401"
    # filas 2 y 4: DE 3 desconocido y otro campo malo -> fila 2
    both = purchase(recharge_fields(de3="310000", de4="12"))
    assert raised(both).field == 4
    assert str(raised(both)) == "la petición no es válida para el códec"
    # fila 4 antes que la falla forzada
    with pytest.raises(RechargeRequestError):
        responder().respond(purchase(recharge_fields(de3="310000")), Cause.INVALID_DN)


def test_errors_move_nothing() -> None:
    resp, original = approved_pair()
    for bad in (purchase(recharge_fields(de3="310000")), purchase(recharge_fields(de4="1")), "x"):
        with pytest.raises(RechargeRequestError):
            resp.respond(bad)
    assert resp.respond(purchase(recharge_fields(de11="000002"))).response.fields[38] == "000002"
    assert cause_of(resp, reversal(original)) is Cause.APPROVED


# ---------------------------------------------------------------- DN oculto


MARK = "7000000000000000001"


def test_subscriber_operation_and_reversal_reprs_hide_the_dn_but_not_the_rest() -> None:
    sub = Subscriber(MARK, 123456)
    op = Operation(OperationKind.RECHARGE, MARK, 424242, "MERCH", None, "0102030405", "030405", "0102", "000001")
    rev = Reversal(OperationKind.RECHARGE, MARK, 424242, "MERCH", "000001", "0102030405", "0102040000", "040000", "0103")
    assert MARK not in repr(sub) + repr(op) + repr(rev)
    assert "123456" in repr(sub)
    for text in (repr(op), repr(rev)):
        assert "424242" in text
        assert "MERCH" in text
    assert "0102030405" in repr(op)
    assert "000001" in repr(rev)


def test_dn_fields_still_compare_and_are_kept() -> None:
    assert Subscriber(DN, 1) == Subscriber(DN, 1)
    assert Subscriber(DN, 1) != Subscriber(OTHER, 1)
    assert Subscriber(DN, 1).dn == DN
    assert [f.name for f in dataclasses.fields(Subscriber)] == ["dn", "balance"]
    for cls in (Subscriber, Operation, Reversal):
        for item in dataclasses.fields(cls):
            assert item.default is dataclasses.MISSING
            assert item.repr is (item.name != "dn")


def test_balance_error_has_a_fixed_text_and_no_chained_exception() -> None:
    platform = Platform(Catalog((Subscriber(DN, 5),), (), (), ()))
    assert platform.balance(DN) == 5
    with pytest.raises(KeyError) as caught:
        platform.balance(MARK)
    error = caught.value
    assert error.args == ("dn no está dado de alta",)
    assert error.__cause__ is None
    assert error.__context__ is None
    text = "".join(traceback.format_exception(error))
    assert MARK not in text
    assert MARK not in repr(error) + str(error)


def test_marked_dn_never_appears_in_success_or_error_paths() -> None:
    cat = Catalog((Subscriber(MARK, 100),), (Package("P1", 50),), (100,), ("BAD",))
    resp = RechargeResponder(cat)
    original = recharge_fields(de2=MARK)
    seen: list[str] = []
    answer = resp.respond(purchase(original))
    seen += [repr(answer), repr(resp.respond(reversal(original)))]
    seen.append(repr(resp.respond(purchase(recharge_fields(de2=MARK, de42="BAD".ljust(15))))))
    for bad in (purchase(recharge_fields(de2=MARK, de3="310000")), purchase(recharge_fields(de2=MARK + "A"))):
        with pytest.raises(RechargeRequestError) as caught:
            resp.respond(bad)
        seen.append("".join(traceback.format_exception(caught.value)).split("\nMessage(")[0])
        seen.append(str(caught.value) + repr(caught.value))
    with pytest.raises(InvalidParameterError) as invalid:
        resp.respond(purchase(original), Cause.INVALID_DN)
    seen.append(str(invalid.value) + repr(invalid.value))
    with pytest.raises(KeyError) as missing:
        Platform(cat).balance("1")
    seen.append("".join(traceback.format_exception(missing.value)))
    for text in seen:
        assert MARK not in text
