from __future__ import annotations

from copy import deepcopy

import iso8583
import pytest
from iso8583.specs import default

from iso8583sim.features.codec import CodecError, Message, decode, encode


BASE_FIELDS = {
    2: "4111111111111111", 3: "000000", 4: "000000012345", 7: "1017173500",
    11: "000124", 12: "173500", 13: "1017", 32: "123456", 37: "000000000001",
    41: "TERM0001", 42: "MERCHANT0000001", 49: "840",
    90: "020000012310171732000000012345600000000000",
}
BASE_0400 = dict(BASE_FIELDS)
BASE_0401 = dict(BASE_FIELDS)
BASE_0410 = {**BASE_FIELDS, 39: "05"}
BASE_0411 = {**BASE_FIELDS, 39: "05"}
BASES = {"0401": BASE_0401, "0411": BASE_0411}
OPTIONAL = {18: "5411", 22: "051", 25: "00"}


def _pyiso_spec() -> dict[str, dict[str, object]]:
    spec = deepcopy(default)
    spec["p"]["data_enc"] = "b"
    spec["1"]["data_enc"] = "b"
    for field, length, variable in (
        ("2", 19, 2), ("3", 6, 0), ("4", 12, 0), ("7", 10, 0), ("11", 6, 0),
        ("12", 6, 0), ("13", 4, 0), ("18", 4, 0), ("22", 3, 0), ("25", 2, 0),
        ("32", 11, 2), ("37", 12, 0), ("38", 6, 0), ("39", 2, 0), ("41", 8, 0),
        ("42", 15, 0), ("48", 999, 3), ("49", 3, 0), ("90", 42, 0),
    ):
        spec[field] = {
            "data_enc": "ascii", "len_enc": "ascii", "len_type": variable,
            "max_len": length, "desc": f"Field {field}",
        }
    return spec


PYISO_SPEC = _pyiso_spec()


def _reference_bytes(mti: str, fields: dict[int, str]) -> bytes:
    data, _ = iso8583.encode({"t": mti, **{str(k): v for k, v in fields.items()}}, PYISO_SPEC)
    return bytes(data)


@pytest.mark.parametrize("mti", ["0401", "0411"])
def test_valid_round_trip_and_bytes_match_pyiso(mti: str) -> None:
    msg = Message(mti, BASES[mti])
    raw = encode(msg)
    assert decode(raw) == msg
    assert raw == _reference_bytes(mti, BASES[mti])
    decoded, _ = iso8583.decode(raw, PYISO_SPEC)
    assert decoded["t"] == mti
    assert {int(k): v for k, v in decoded.items() if k.isdigit() and k != "1"} == msg.fields


@pytest.mark.parametrize(
    ("repeat", "original", "fields"),
    [("0401", "0400", BASE_0400), ("0411", "0410", BASE_0410)],
)
def test_bytes_differ_from_original_only_in_mti(repeat: str, original: str, fields: dict[int, str]) -> None:
    repeated = encode(Message(repeat, fields))
    base = encode(Message(original, fields))
    assert repeated[:4] == repeat.encode("ascii")
    assert base[:4] == original.encode("ascii")
    assert repeated[4:] == base[4:]


@pytest.mark.parametrize(
    ("mti", "missing"),
    [("0401", 90), ("0411", 90), ("0411", 39)],
)
def test_encode_rejects_missing_required_field(mti: str, missing: int) -> None:
    fields = {k: v for k, v in BASES[mti].items() if k != missing}
    with pytest.raises(CodecError) as exc:
        encode(Message(mti, fields))
    assert exc.value.field == missing


@pytest.mark.parametrize("mti", ["0401", "0411"])
def test_optional_fields_18_22_25_are_valid(mti: str) -> None:
    msg = Message(mti, {**BASES[mti], **OPTIONAL})
    raw = encode(msg)
    assert decode(raw) == msg
    assert raw == _reference_bytes(mti, msg.fields)


@pytest.mark.parametrize(
    ("mti", "extra_field", "value"),
    [
        ("0401", 39, "00"),
        ("0401", 38, "ABC123"),
        ("0411", 38, "ABC123"),
        ("0401", 48, "X"),
        ("0411", 48, "X"),
    ],
)
def test_encode_rejects_prohibited_field(mti: str, extra_field: int, value: str) -> None:
    with pytest.raises(CodecError) as exc:
        encode(Message(mti, {**BASES[mti], extra_field: value}))
    assert exc.value.field == extra_field


@pytest.mark.parametrize("mti", ["0200", "0210"])
def test_de90_still_rejected_in_authorization(mti: str) -> None:
    fields = {k: v for k, v in BASE_FIELDS.items() if k != 90}
    fields.update(OPTIONAL if mti == "0200" else {})
    if mti == "0210":
        fields.update({39: "00", 38: "ABC123"})
    assert decode(encode(Message(mti, fields))) == Message(mti, fields)
    with pytest.raises(CodecError) as exc:
        encode(Message(mti, {**fields, 90: BASE_FIELDS[90]}))
    assert exc.value.field == 90


def test_0210_coherence_38_39_still_applies() -> None:
    base = {k: v for k, v in BASE_FIELDS.items() if k != 90}
    with pytest.raises(CodecError) as exc:
        encode(Message("0210", {**base, 39: "05", 38: "ABC123"}))
    assert exc.value.field == 38
    with pytest.raises(CodecError) as exc:
        encode(Message("0210", {**base, 39: "00"}))
    assert exc.value.field in {38, 39}


def test_0411_with_de39_00_without_de38_is_valid() -> None:
    msg = Message("0411", {**BASE_FIELDS, 39: "00"})
    assert decode(encode(msg)) == msg


@pytest.mark.parametrize(
    ("mti", "extra_field", "value"),
    [
        ("0401", 39, "00"),
        ("0401", 38, "ABC123"),
        ("0411", 38, "ABC123"),
        ("0401", 48, "X"),
        ("0411", 48, "X"),
    ],
)
def test_decode_rejects_prohibited_field(mti: str, extra_field: int, value: str) -> None:
    raw = _reference_bytes(mti, {**BASES[mti], extra_field: value})
    with pytest.raises(CodecError) as exc:
        decode(raw)
    assert exc.value.field == extra_field


@pytest.mark.parametrize("mti", ["0420", "0421"])
def test_other_reversal_mti_remain_unknown(mti: str) -> None:
    with pytest.raises(CodecError) as exc:
        encode(Message(mti, BASE_0400))
    assert exc.value.field is None
    raw = _reference_bytes(mti, BASE_0400)
    with pytest.raises(CodecError) as exc:
        decode(raw)
    assert exc.value.field is None
