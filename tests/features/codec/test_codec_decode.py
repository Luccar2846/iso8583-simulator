from __future__ import annotations

from copy import deepcopy

import iso8583
import pytest
from hypothesis import given, settings, strategies as st
from iso8583.specs import default

from iso8583sim.features.codec import CodecError, Message, decode, encode


BASE_0200 = {
    2: "4111111111111111", 3: "000000", 4: "000000012345", 7: "1017173200",
    11: "000123", 12: "173200", 13: "1017", 18: "5411", 22: "051", 25: "00",
    32: "123456", 37: "000000000001", 41: "TERM0001", 42: "MERCHANT0000001", 49: "840",
}
BASE_0210 = {k: v for k, v in BASE_0200.items() if k not in {18, 22, 25}}
BASE_0210.update({39: "00", 38: "ABC123"})
BASE_0400 = {
    2: BASE_0200[2], 3: BASE_0200[3], 4: BASE_0200[4], 7: "1017173500", 11: "000124",
    12: "173500", 13: "1017", 32: "123456", 37: "000000000001", 41: "TERM0001",
    42: "MERCHANT0000001", 49: "840", 90: "020000012310171732000000012345600000000000",
}
BASE_0410 = dict(BASE_0400)
BASE_0410[39] = "05"
BASES = {"0200": BASE_0200, "0210": BASE_0210, "0400": BASE_0400, "0410": BASE_0410}


def _pyiso_spec() -> dict[str, dict[str, object]]:
    spec = deepcopy(default)
    spec["p"]["data_enc"] = "b"
    spec["1"]["data_enc"] = "b"
    for field, kind, length, variable in (
        ("2", "n", 19, 2), ("3", "n", 6, 0), ("4", "n", 12, 0),
        ("7", "n", 10, 0), ("11", "n", 6, 0), ("12", "n", 6, 0),
        ("13", "n", 4, 0), ("18", "n", 4, 0), ("22", "n", 3, 0),
        ("25", "n", 2, 0), ("32", "n", 11, 2), ("37", "an", 12, 0),
        ("38", "an", 6, 0), ("39", "an", 2, 0), ("41", "ans", 8, 0),
        ("42", "ans", 15, 0), ("48", "ans", 999, 3), ("49", "n", 3, 0),
        ("90", "n", 42, 0),
    ):
        spec[field] = {
            "data_enc": "ascii", "len_enc": "ascii", "len_type": variable,
            "max_len": length, "desc": f"Field {field} ({kind})",
        }
    return spec


PYISO_SPEC = _pyiso_spec()


def _wire(mti: str, fields: dict[int, str]) -> bytes:
    message = {"t": mti, **{str(field): value for field, value in fields.items()}}
    packed, _ = iso8583.encode(message, PYISO_SPEC)
    return bytes(packed)


def _without(fields: dict[int, str], field: int) -> dict[int, str]:
    result = dict(fields)
    result.pop(field, None)
    return result


def _with(fields: dict[int, str], field: int, value: str) -> dict[int, str]:
    result = dict(fields)
    result[field] = value
    return result


def _assert_decode_error(data: bytes, field: int | None = None) -> None:
    with pytest.raises(CodecError) as excinfo:
        decode(data)
    assert excinfo.value.field == field


@pytest.mark.parametrize("mti", ["0100", "0420"])
def test_out_of_profile_mti_rejected_by_encode(mti: str) -> None:
    with pytest.raises(CodecError):
        encode(Message(mti, BASE_0200))


def test_out_of_profile_mti_rejected_by_decode() -> None:
    for mti in ("0100", "0420"):
        _assert_decode_error(_wire(mti, BASE_0200))


@pytest.mark.parametrize(
    "mti,fields,field",
    [
        *(('0200', _without(BASE_0200, field), field) for field in (2, 3, 4, 7, 11, 12, 13, 18, 22, 25, 32, 37, 41, 42, 49)),
        ("0210", _without(BASE_0210, 39), 39),
        ("0400", _without(BASE_0400, 90), 90),
    ],
)
def test_decode_rejects_missing_required_field(mti: str, fields: dict[int, str], field: int) -> None:
    _assert_decode_error(_wire(mti, fields), field)


@pytest.mark.parametrize(
    "mti,fields,field",
    [
        ("0200", _with(BASE_0200, 90, BASE_0400[90]), 90),
        ("0200", _with(BASE_0200, 39, "00"), 39),
        ("0400", _with(BASE_0400, 38, "ABC123"), 38),
        ("0400", _with(BASE_0400, 48, "X"), 48),
        ("0410", _with(BASE_0410, 38, "ABC123"), 38),
    ],
)
def test_decode_rejects_field_not_allowed_for_mti(mti: str, fields: dict[int, str], field: int) -> None:
    _assert_decode_error(_wire(mti, fields), field)


def test_decode_rejects_incoherent_de38_de39() -> None:
    declined_with_auth = _with(BASE_0210, 39, "05")
    _assert_decode_error(_wire("0210", declined_with_auth), 38)
    approved_without_auth = _without(BASE_0210, 38)
    _assert_decode_error(_wire("0210", approved_without_auth), 38)


@st.composite
def valid_messages(draw: st.DrawFn) -> Message:
    mti = draw(st.sampled_from(["0200", "0210", "0400", "0410"]))
    fields = dict(BASES[mti])
    if mti == "0200":
        for field in (18, 22, 25):
            if draw(st.booleans()):
                fields[field] = draw(st.text(alphabet="0123456789", min_size={18:4,22:3,25:2}[field], max_size={18:4,22:3,25:2}[field]))
    if mti in {"0200", "0210"} and draw(st.booleans()):
        fields[48] = draw(st.text(alphabet=" !~ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=999))
    if mti == "0210":
        response = draw(st.sampled_from(["00", "05", "12", "91"]))
        fields[39] = response
        if response == "00":
            fields[38] = "ABC123"
        else:
            fields.pop(38, None)
    return Message(mti, fields)


def _mutate(data: bytes, operation: int, point: int, extra: int) -> bytes:
    if operation == 0 and data:
        return data[:point] + bytes([data[point] ^ (1 << (extra % 8))]) + data[point + 1 :]
    if operation == 1:
        return data[:point]
    if operation == 2:
        return data[:point] + bytes([extra & 0xFF]) + data[point:]
    if data:
        start = min(point, len(data) - 1)
        width = max(1, min(extra, len(data) - start))
        return data[: start + width] + data[start : start + width] + data[start + width :]
    return data


@pytest.mark.parametrize("operation", [0, 1, 2, 3])
@given(valid_messages(), st.integers(min_value=0, max_value=255), st.integers(min_value=0, max_value=255))
@settings(max_examples=200)
def test_fuzz_mutations_are_codecerror_or_exactly_reproducible(operation: int, message: Message, point_seed: int, extra: int) -> None:
    packed = encode(message)
    point = point_seed % max(1, len(packed))
    mutated = _mutate(packed, operation, point, extra)
    try:
        result = decode(mutated)
    except CodecError:
        return
    assert isinstance(result, Message)
    assert encode(result) == mutated
