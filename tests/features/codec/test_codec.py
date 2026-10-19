from __future__ import annotations

from copy import deepcopy

import iso8583
import pytest
from hypothesis import given, settings, strategies as st
from iso8583.specs import default

from iso8583sim.features.codec import CodecError, Message, decode, encode


V1 = bytes.fromhex(
    "303230307238448108C08000313634313131313131313131313131313131303030303030303030303030303132333435313031373137333230303030303132333137333230303130313735343131303531303030363132333435363030303030303030303030315445524D303030314D45524348414E5430303030303031383430"
)
V1_FIELDS = {
    2: "4111111111111111", 3: "000000", 4: "000000012345", 7: "1017173200",
    11: "000123", 12: "173200", 13: "1017", 18: "5411", 22: "051", 25: "00",
    32: "123456", 37: "000000000001", 41: "TERM0001", 42: "MERCHANT0000001", 49: "840",
}
V2 = bytes.fromhex(
    "30343030F238000108C080000000004000000000313634313131313131313131313131313131303030303030303030303030303132333435313031373137333530303030303132343137333530303130313730363132333435363030303030303030303030315445524D303030314D45524348414E5430303030303031383430303230303030303132333130313731373332303030303030303132333435363030303030303030303030"
)
V2_FIELDS = {
    2: V1_FIELDS[2], 3: V1_FIELDS[3], 4: V1_FIELDS[4], 7: "1017173500", 11: "000124",
    12: "173500", 13: "1017", 32: "123456", 37: "000000000001", 41: "TERM0001",
    42: "MERCHANT0000001", 49: "840", 90: "020000012310171732000000012345600000000000",
}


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
BASE_0200 = dict(V1_FIELDS)
BASE_0210 = {**{k: v for k, v in V1_FIELDS.items() if k not in {18, 22, 25}}, 39: "00", 38: "ABC123"}
BASE_0400 = dict(V2_FIELDS)
BASE_0410 = {**V2_FIELDS, 39: "05"}
BASES = {"0200": BASE_0200, "0210": BASE_0210, "0400": BASE_0400, "0410": BASE_0410}


def test_literal_vectors_round_trip() -> None:
    m1 = Message("0200", V1_FIELDS)
    m2 = Message("0400", V2_FIELDS)
    assert encode(m1) == V1
    assert decode(V1) == m1
    assert encode(m2) == V2
    assert decode(V2) == m2


def test_valid_message_for_each_mti_and_de48_boundaries() -> None:
    for mti, fields in BASES.items():
        msg = Message(mti, fields)
        assert decode(encode(msg)) == msg
    for size in (1, 999):
        fields = {**V1_FIELDS, 48: "X" * size}
        msg = Message("0200", fields)
        assert decode(encode(msg)) == msg
    declined_fields = dict(BASE_0210)
    declined_fields[39] = "05"
    declined_fields.pop(38)
    declined = Message("0210", declined_fields)
    assert decode(encode(declined)) == declined


def test_contrast_pyiso_vectors_and_messages() -> None:
    for message in [Message("0200", V1_FIELDS), Message("0400", V2_FIELDS), *(Message(m, f) for m, f in BASES.items())]:
        py_fields = {str(field): value for field, value in message.fields.items()}
        reference_bytes, _ = iso8583.encode({"t": message.mti, **py_fields}, PYISO_SPEC)
        assert encode(message) == bytes(reference_bytes)
        decoded, _ = iso8583.decode(encode(message), PYISO_SPEC)
        assert decoded["t"] == message.mti
        assert {int(k): v for k, v in decoded.items() if k.isdigit() and k != "1"} == message.fields


def test_encode_rejects_unknown_mti() -> None:
    with pytest.raises(CodecError) as exc:
        encode(Message("9999", {}))
    assert exc.value.field is None
    with pytest.raises(CodecError):
        encode(Message(None, {}))  # type: ignore[arg-type]


def test_encode_rejects_non_message() -> None:
    with pytest.raises(CodecError):
        encode(object())  # type: ignore[arg-type]


@pytest.mark.parametrize("field", [14, 19, 28, 35, 43, 52, 54, 128])
def test_encode_rejects_out_of_profile_field(field: int) -> None:
    fields = dict(V1_FIELDS)
    fields[field] = "1"
    with pytest.raises(CodecError) as exc:
        encode(Message("0200", fields))
    assert exc.value.field == field


@pytest.mark.parametrize("field", ["3", 3.5, True])
def test_encode_rejects_non_integer_field_key(field: object) -> None:
    with pytest.raises(CodecError):
        encode(Message("0200", {**V1_FIELDS, field: "000000"}))  # type: ignore[dict-item]


def test_encode_rejects_field_not_allowed_for_mti() -> None:
    with pytest.raises(CodecError) as exc:
        encode(Message("0400", {**V2_FIELDS, 48: "X"}))
    assert exc.value.field == 48


@pytest.mark.parametrize("field", [2, 3, 4, 7, 11, 12, 13, 18, 22, 25, 32, 37, 41, 42, 49])
def test_encode_rejects_missing_required_field(field: int) -> None:
    fields = dict(V1_FIELDS)
    fields.pop(field)
    with pytest.raises(CodecError) as exc:
        encode(Message("0200", fields))
    assert exc.value.field == field


def test_encode_rejects_bad_fixed_length_and_variable_empty_or_oversized() -> None:
    with pytest.raises(CodecError) as exc:
        encode(Message("0200", {**V1_FIELDS, 3: "123"}))
    assert exc.value.field == 3
    for value in ("", "X" * 20):
        with pytest.raises(CodecError) as exc:
            encode(Message("0200", {**V1_FIELDS, 2: value}))
        assert exc.value.field == 2
    with pytest.raises(CodecError) as exc:
        encode(Message("0200", {**V1_FIELDS, 32: "1" * 100}))
    assert exc.value.field == 32


@pytest.mark.parametrize("field,value", [(3, "12A456"), (3, "１２３４５６"), (37, "ABC!12345678"), (41, "TERM\n001")])
def test_encode_rejects_invalid_characters(field: int, value: str) -> None:
    with pytest.raises(CodecError) as exc:
        encode(Message("0200", {**V1_FIELDS, field: value}))
    assert exc.value.field == field


@pytest.mark.parametrize("response_code,auth", [("00", False), ("05", True)])
def test_encode_rejects_incoherent_de38_de39(response_code: str, auth: bool) -> None:
    fields = dict(BASE_0210)
    fields[39] = response_code
    if not auth:
        fields.pop(38)
    with pytest.raises(CodecError) as exc:
        encode(Message("0210", fields))
    assert exc.value.field == 38


def test_decode_rejects_short_mti_bitmap_and_unknown_mti() -> None:
    for data, field in ((b"", None), (b"0200", 1), (b"9999" + b"\x00" * 8, None), (b"02A0" + b"\x00" * 8, None)):
        with pytest.raises(CodecError) as exc:
            decode(data)
        assert exc.value.field == field


def test_decode_rejects_bad_bitmap_and_secondary_bitmap() -> None:
    # Primary bit 1 set but no secondary field bits.
    bad_secondary = b"0200" + bytes([0x80]) + b"\x00" * 7 + b"\x00" * 8
    with pytest.raises(CodecError) as exc:
        decode(bad_secondary)
    assert exc.value.field == 1
    # Secondary DE 65 is outside the profile.
    out_of_profile = b"0200" + bytes([0x80]) + b"\x00" * 7 + bytes([0x80]) + b"\x00" * 7
    with pytest.raises(CodecError) as exc:
        decode(out_of_profile)
    assert exc.value.field == 65


def test_decode_rejects_truncated_fields_bad_length_and_trailing_bytes() -> None:
    valid = encode(Message("0200", V1_FIELDS))
    with pytest.raises(CodecError):
        decode(valid[:-1])
    with pytest.raises(CodecError):
        decode(valid + b"x")
    malformed = bytearray(valid)
    # DE 3 follows MTI+primary bitmap and LL-prefixed DE 2.
    malformed[4 + 8 + 2 + 16] = ord("A")
    with pytest.raises(CodecError) as exc:
        decode(bytes(malformed))
    assert exc.value.field == 3


def test_decode_rejects_invalid_length_prefix_and_response_condition() -> None:
    valid = bytearray(encode(Message("0200", V1_FIELDS)))
    valid[12:14] = b"A1"
    with pytest.raises(CodecError) as exc:
        decode(bytes(valid))
    assert exc.value.field == 2
    with pytest.raises(CodecError) as exc:
        decode(encode(Message("0210", {**BASE_0210, 39: "05", 38: "ABC123"})))
    assert exc.value.field == 38


def test_decode_only_returns_message_or_codecerror_for_arbitrary_bytes() -> None:
    @given(st.binary(max_size=256))
    @settings(max_examples=200)
    def check(data: bytes) -> None:
        try:
            result = decode(data)
        except CodecError:
            return
        assert isinstance(result, Message)

    check()


def _field_strategy(field: int) -> st.SearchStrategy[str]:
    if field == 2:
        return st.text(alphabet="0123456789", min_size=1, max_size=19)
    if field == 32:
        return st.text(alphabet="0123456789", min_size=1, max_size=11)
    if field == 48:
        return st.text(alphabet=" !~AZaz09", min_size=1, max_size=999)
    spec = {
        3: ("0123456789", 6), 4: ("0123456789", 12), 7: ("0123456789", 10),
        11: ("0123456789", 6), 12: ("0123456789", 6), 13: ("0123456789", 4),
        18: ("0123456789", 4), 22: ("0123456789", 3), 25: ("0123456789", 2),
        37: (" ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789", 12),
        38: (" ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789", 6),
        39: (" ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789", 2),
        41: (" !~ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789", 8),
        42: (" !~ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789", 15),
        49: ("0123456789", 3), 90: ("0123456789", 42),
    }[field]
    alphabet, length = spec
    return st.text(alphabet=alphabet, min_size=length, max_size=length)


@st.composite
def valid_messages(draw: st.DrawFn) -> Message:
    mti = draw(st.sampled_from(["0200", "0210", "0400", "0410"]))
    fields = dict(BASES[mti])
    for field in (18, 22, 25, 48):
        allowed = field in {18, 22, 25} and mti == "0200" or field == 48 and mti in {"0200", "0210"}
        if allowed and draw(st.booleans()):
            fields[field] = draw(_field_strategy(field))
    if mti == "0210":
        response = draw(st.sampled_from(["00", "05", "12", "91"]))
        fields[39] = response
        if response == "00":
            fields[38] = draw(_field_strategy(38))
        else:
            fields.pop(38, None)
    if mti == "0410":
        fields[39] = draw(st.sampled_from(["00", "05", "12", "91"]))
    return Message(mti, fields)


@given(valid_messages())
@settings(max_examples=100)
def test_codec_round_trip_properties(message: Message) -> None:
    packed = encode(message)
    assert decode(packed) == message
    assert encode(decode(packed)) == packed
    py_message = {"t": message.mti, **{str(k): v for k, v in message.fields.items()}}
    reference, _ = iso8583.encode(py_message, PYISO_SPEC)
    assert packed == bytes(reference)
    py_decoded, _ = iso8583.decode(packed, PYISO_SPEC)
    assert py_decoded == py_message
