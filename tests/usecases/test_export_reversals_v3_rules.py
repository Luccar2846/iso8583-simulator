"""Reglas del esquema 3 que las otras pruebas v3 no aislaban: solo palabra clave, orden previo a
la serialización, formato de ``timestamp``, orden de ``fields`` y causa exacta ``"retry"``."""

import dataclasses
import enum
import json
from datetime import datetime, timedelta, timezone

import pytest

from iso8583sim.usecases.export_reversals import export_reversals_jsonl, reversal_to_dict
from iso8583sim.usecases.reversals import ReversalRecord
from iso8583sim.features.codec import Message
from iso8583sim.features.export import ExportError


def _rec(original_index=7, cause="void", response=True, **changes):
    """Registro armado a mano; los bytes son arbitrarios."""
    base = ReversalRecord(
        original_index=original_index,
        timestamp=datetime(2026, 3, 4, 5, 6, 7),
        cause=cause,
        request=Message("0400", {11: "000001", 2: "4000000000000002"}),
        response=Message("0410", {39: "00", 11: "000001"}) if response else None,
        request_wire=b"\x00\xab",
        response_wire=b"\x10\xff" if response else None,
    )
    return dataclasses.replace(base, **changes)


def _lines(path):
    data = path.read_bytes()
    assert data == b"" or data.endswith(b"\n")
    return [json.loads(line) for line in data.split(b"\n")[:-1]]


def _nothing_left(tmp_path):
    assert list(tmp_path.iterdir()) == []


# --- reversal_to_dict: solo por palabra clave ---


def test_reversal_to_dict_schema_version_is_keyword_only():
    with pytest.raises(TypeError):
        reversal_to_dict(_rec(), 0, 3)


def test_reversal_to_dict_retry_of_is_keyword_only():
    with pytest.raises(TypeError):
        reversal_to_dict(_rec(), 0, 3, 1)
    with pytest.raises(TypeError):
        reversal_to_dict(_rec(), 0, 2, None)


def test_reversal_to_dict_keywords_work_in_any_order():
    result = reversal_to_dict(_rec(cause="retry"), 2, retry_of=1, schema_version=3)
    assert result["retry_of"] == 1 and result["schema_version"] == 3


def test_export_schema_version_is_keyword_only_with_overwrite_too(tmp_path):
    with pytest.raises(TypeError):
        export_reversals_jsonl(tmp_path / "a.jsonl", (_rec(),), True, 3)
    _nothing_left(tmp_path)


# --- las filas 1 a 3 y los errores de path se detectan antes de serializar ---


def _unserializable_later():
    """Tupla válida para el esquema 3 cuya serialización falla en la 2.ª línea."""
    return (_rec(1), _rec(2, cause=object()))


def _broken_timestamp():
    """Registro cuya construcción de línea lanzaría AttributeError si se serializara."""
    return dataclasses.replace(_rec(), timestamp=None)


@pytest.mark.parametrize("version", [2, 3])
def test_path_error_is_detected_before_serializing(tmp_path, version):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(123, (_broken_timestamp(),), schema_version=version)
    assert info.value.parameter == "path"
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(123, _unserializable_later(), schema_version=version)
    assert info.value.parameter == "path"


@pytest.mark.parametrize("version", [2, 3])
def test_overwrite_error_is_detected_before_serializing(tmp_path, version):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(
            tmp_path / "a.jsonl", (_broken_timestamp(),), "si", schema_version=version
        )
    assert info.value.parameter == "overwrite"
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(
            tmp_path / "a.jsonl", _unserializable_later(), "si", schema_version=version
        )
    assert info.value.parameter == "overwrite"
    _nothing_left(tmp_path)


@pytest.mark.parametrize("version", [2, 3])
def test_missing_parent_is_detected_before_serializing(tmp_path, version):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(
            tmp_path / "no" / "a.jsonl", (_broken_timestamp(),), schema_version=version
        )
    assert info.value.parameter == "path"
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(
            tmp_path / "no" / "a.jsonl", _unserializable_later(), schema_version=version
        )
    assert info.value.parameter == "path"
    _nothing_left(tmp_path)


@pytest.mark.parametrize("version", [2, 3])
def test_existing_destination_is_detected_before_serializing(tmp_path, version):
    target = tmp_path / "a.jsonl"
    target.write_bytes(b"previo\n")
    for items in ((_broken_timestamp(),), _unserializable_later()):
        with pytest.raises(ExportError) as info:
            export_reversals_jsonl(target, items, schema_version=version)
        assert info.value.parameter == "path"
    assert target.read_bytes() == b"previo\n"


def test_rows_1_to_3_are_detected_before_serializing(tmp_path):
    path = tmp_path / "a.jsonl"
    # fila 1
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(path, (_broken_timestamp(), None), schema_version=3)
    assert info.value.parameter == "reversals"
    # fila 2
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(path, (_broken_timestamp(),), schema_version=4)
    assert info.value.parameter == "schema_version"
    # fila 3, esquema 3
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(
            path, (_broken_timestamp(), _rec(9, "retry")), schema_version=3
        )
    assert info.value.parameter == "reversals"
    # fila 3, esquema 2
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(path, (_broken_timestamp(), _rec(response=False)))
    assert info.value.parameter == "reversals"
    _nothing_left(tmp_path)


# --- fila 2: tipo exacto ---


class _IntLike(int):
    pass


class _Version(enum.IntEnum):
    THREE = 3


@pytest.mark.parametrize("bad", [_IntLike(3), _IntLike(2), _Version.THREE])
def test_row2_int_subclasses_are_rejected(tmp_path, bad):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "a.jsonl", (_rec(),), schema_version=bad)
    assert info.value.parameter == "schema_version"
    _nothing_left(tmp_path)


def test_row1_generator_is_rejected(tmp_path):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(
            tmp_path / "a.jsonl", (item for item in (_rec(),)), schema_version=3
        )
    assert info.value.parameter == "reversals"


# --- fila 3: adyacencia solo hacia atrás ---


def test_row3_same_original_after_the_retry_does_not_count(tmp_path):
    for items in (
        (_rec(5, "retry"), _rec(5, "timeout", response=False)),
        (_rec(5, "retry"), _rec(5, "retry")),
        (_rec(1, "void"), _rec(5, "retry"), _rec(5, "timeout", response=False)),
    ):
        with pytest.raises(ExportError) as info:
            export_reversals_jsonl(tmp_path / "a.jsonl", items, schema_version=3)
        assert info.value.parameter == "reversals"
        _nothing_left(tmp_path)


# --- causa exacta "retry" ---


def test_only_the_exact_cause_retry_gets_a_link_and_is_validated(tmp_path):
    items = (
        _rec(1, "Retry"),
        _rec(2, "retry "),
        _rec(3, "RETRY"),
        _rec(4, "timeout", response=False),
        _rec(4, "retry"),
    )
    path = tmp_path / "a.jsonl"
    assert export_reversals_jsonl(path, items, schema_version=3) == 5
    assert [line["retry_of"] for line in _lines(path)] == [None, None, None, None, 3]
    assert [line["cause"] for line in _lines(path)] == [
        "Retry", "retry ", "RETRY", "timeout", "retry",
    ]


def test_schema_3_void_and_timeout_never_get_a_link(tmp_path):
    items = (_rec(4, "timeout", response=False), _rec(4, "void"), _rec(4, "timeout"))
    path = tmp_path / "a.jsonl"
    export_reversals_jsonl(path, items, schema_version=3)
    assert [line["retry_of"] for line in _lines(path)] == [None, None, None]


# --- timestamp ---


@pytest.mark.parametrize("version", [2, 3])
def test_timestamp_format_pads_and_drops_fraction_and_zone(version):
    moment = datetime(5, 1, 2, 3, 4, 5, 678901, tzinfo=timezone(timedelta(hours=-4)))
    result = reversal_to_dict(_rec(timestamp=moment), 0, schema_version=version)
    assert result["timestamp"] == "0005-01-02T03:04:05"
    result = reversal_to_dict(_rec(timestamp=datetime(2026, 12, 31, 23, 59, 59)), 0, schema_version=version)
    assert result["timestamp"] == "2026-12-31T23:59:59"


# --- objeto-mensaje ---


@pytest.mark.parametrize("version", [2, 3])
def test_fields_are_in_numeric_order_for_request_and_response(version):
    request = Message("0400", {100: "c", 9: "a", 64: "b", 128: "d", 10: "e"})
    response = Message("0410", {39: "00", 100: "c", 2: "x", 11: "y"})
    item = dataclasses.replace(_rec(), request=request, response=response)
    result = reversal_to_dict(item, 0, schema_version=version)
    assert list(result["request"]["fields"]) == ["9", "10", "64", "100", "128"]
    assert list(result["response"]["fields"]) == ["2", "11", "39", "100"]
    assert result["request"]["fields"]["100"] == "c"
    assert result["response"]["mti"] == "0410" and result["request"]["mti"] == "0400"


def test_wire_hex_is_lowercase_and_uses_the_record_bytes_for_both_messages():
    item = _rec(request_wire=b"\xAB\xCD\x0F", response_wire=b"\xEF\x01")
    result = reversal_to_dict(item, 0, schema_version=3)
    assert result["request"]["wire_hex"] == "abcd0f"
    assert result["response"]["wire_hex"] == "ef01"


def test_cause_is_copied_as_is(tmp_path):
    assert reversal_to_dict(_rec(cause="otra"), 0, schema_version=3)["cause"] == "otra"


# --- bytes exactos de una línea sin reintento (esquema 3) ---


def test_v3_file_bytes_exact_for_a_void_line_with_response(tmp_path):
    path = tmp_path / "a.jsonl"
    export_reversals_jsonl(path, (_rec(7, "void"),), schema_version=3)
    assert path.read_bytes() == (
        b'{"schema_version":3,"record_type":"reversal","index":0,"original_index":7,'
        b'"timestamp":"2026-03-04T05:06:07","cause":"void","retry_of":null,'
        b'"request":{"mti":"0400","wire_hex":"00ab","fields":{"2":"4000000000000002","11":"000001"}},'
        b'"response":{"mti":"0410","wire_hex":"10ff","fields":{"11":"000001","39":"00"}},'
        b'"label":null}\n'
    )


def test_v3_lines_are_in_tuple_order_and_index_is_the_position(tmp_path):
    items = (_rec(30, "void"), _rec(10, "void"), _rec(20, "void"))
    path = tmp_path / "a.jsonl"
    assert export_reversals_jsonl(path, items, schema_version=3) == 3
    lines = _lines(path)
    assert [line["original_index"] for line in lines] == [30, 10, 20]
    assert [line["index"] for line in lines] == [0, 1, 2]


def test_schema_2_arguments_are_not_modified(tmp_path):
    items = (_rec(1), _rec(2, "retry"))
    snapshot = tuple(dataclasses.replace(item) for item in items)
    export_reversals_jsonl(tmp_path / "a.jsonl", items)
    assert items == snapshot
