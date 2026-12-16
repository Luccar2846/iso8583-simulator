"""Exportación de reversos a JSONL (esquema 2): objeto de línea, archivo, validación y atomicidad."""

import copy
import dataclasses
import json
import os
from collections import namedtuple
from datetime import datetime, timedelta, timezone

import pytest

from iso8583sim.domain.batch import BatchRecord
from iso8583sim.usecases.batch import generate_batch
from iso8583sim.usecases.export_reversals import (
    RECORD_TYPE,
    REVERSAL_SCHEMA_VERSION,
    export_reversals_jsonl,
    reversal_to_dict,
)
from iso8583sim.domain.reversals import ReversalRecord
from iso8583sim.usecases.reversals import generate_reversals
from iso8583sim.features.codec import Message
from iso8583sim.features.export import ExportError

_KEYS = [
    "schema_version",
    "record_type",
    "index",
    "original_index",
    "timestamp",
    "cause",
    "request",
    "response",
    "label",
]
_MESSAGE_KEYS = ["mti", "wire_hex", "fields"]


def _reversal(**changes: object) -> ReversalRecord:
    """Reverso armado a mano; los bytes son arbitrarios (no son la codificación del mensaje)."""
    base = ReversalRecord(
        original_index=7,
        timestamp=datetime(2026, 3, 4, 5, 6, 7),
        cause="void",
        request=Message("0400", {11: "000001", 2: "4000000000000002", 90: "X"}),
        response=Message("0410", {39: "00", 11: "000001"}),
        request_wire=b"\x00\xab\xcd\xefZ",
        response_wire=b"\x10\xff",
    )
    return dataclasses.replace(base, **changes)


def _lines(path):
    data = path.read_bytes()
    assert data == b"" or data.endswith(b"\n")
    return [json.loads(line) for line in data.split(b"\n")[:-1]]


def _mixed():
    """Reversos reales de ambas causas, con ``original_index`` distinto de la posición."""
    records = generate_batch(3, 40, datetime(2026, 3, 2))
    result = generate_reversals(records, 5, 300, 300)
    assert {item.cause for item in result} == {"void", "timeout"}
    assert any(item.original_index != position for position, item in enumerate(result))
    return result


def _no_leftovers(tmp_path):
    assert list(tmp_path.iterdir()) == []


# --- reversal_to_dict ---


def test_dict_keys_order_and_values():
    item = _reversal()
    result = reversal_to_dict(item, 3)
    assert list(result) == _KEYS
    assert result["schema_version"] == 2 and type(result["schema_version"]) is int
    assert REVERSAL_SCHEMA_VERSION == 2 and RECORD_TYPE == "reversal"
    assert result["record_type"] == "reversal"
    assert result["index"] == 3
    assert result["original_index"] == 7
    assert result["timestamp"] == "2026-03-04T05:06:07"
    assert result["cause"] == "void"
    assert result["label"] is None


def test_message_objects_keys_order_and_content():
    result = reversal_to_dict(_reversal(), 0)
    assert list(result["request"]) == _MESSAGE_KEYS
    assert list(result["response"]) == _MESSAGE_KEYS
    assert result["request"]["mti"] == "0400"
    assert result["response"]["mti"] == "0410"
    assert result["request"]["fields"] == {"2": "4000000000000002", "11": "000001", "90": "X"}
    assert result["response"]["fields"] == {"11": "000001", "39": "00"}


def test_wire_hex_is_the_record_bytes_in_lowercase():
    result = reversal_to_dict(_reversal(), 0)
    assert result["request"]["wire_hex"] == "00abcdef5a"
    assert result["response"]["wire_hex"] == "10ff"


def test_wire_hex_is_not_re_encoded_from_the_message():
    # Bytes distintos de lo que codificaría el mensaje: deben viajar tal cual.
    result = reversal_to_dict(_reversal(request_wire=b"", response_wire=b"\x01"), 0)
    assert result["request"]["wire_hex"] == ""
    assert result["response"]["wire_hex"] == "01"


def test_fields_in_numeric_ascending_order_not_textual():
    message = Message("0400", {100: "c", 2: "a", 11: "b"})
    result = reversal_to_dict(_reversal(request=message), 0)
    assert list(result["request"]["fields"]) == ["2", "11", "100"]
    assert list(json.loads(json.dumps(result["request"]["fields"]))) == ["2", "11", "100"]


def test_index_is_the_argument_and_original_index_the_record_attribute():
    result = reversal_to_dict(_reversal(original_index=1000), 5)
    assert result["index"] == 5
    assert result["original_index"] == 1000


def test_index_and_original_index_are_independent_of_each_other():
    assert reversal_to_dict(_reversal(original_index=2), 9)["index"] == 9
    assert reversal_to_dict(_reversal(original_index=9), 2)["original_index"] == 9


def test_cause_is_taken_as_is():
    assert reversal_to_dict(_reversal(cause="timeout"), 0)["cause"] == "timeout"
    assert reversal_to_dict(_reversal(cause="otra"), 0)["cause"] == "otra"


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (datetime(2026, 12, 31, 23, 59, 58), "2026-12-31T23:59:58"),
        (datetime(1, 2, 3, 4, 5, 6), "0001-02-03T04:05:06"),
        (datetime(999, 12, 1, 0, 0, 0), "0999-12-01T00:00:00"),
        (datetime(2026, 3, 4, 5, 6, 7, 987654), "2026-03-04T05:06:07"),
        (
            datetime(2026, 3, 4, 5, 6, 7, 123456, tzinfo=timezone(timedelta(hours=-5))),
            "2026-03-04T05:06:07",
        ),
        (datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc), "2026-01-02T03:04:05"),
    ],
)
def test_timestamp_format(moment, expected):
    assert reversal_to_dict(_reversal(timestamp=moment), 0)["timestamp"] == expected


def test_reversal_to_dict_does_not_modify_the_record():
    item = _reversal()
    before = copy.deepcopy(item)
    reversal_to_dict(item, 4)
    assert item == before
    assert list(item.request.fields) == [11, 2, 90]


# --- export_reversals_jsonl: archivo ---


def test_empty_tuple_creates_an_empty_file(tmp_path):
    path = tmp_path / "r.jsonl"
    assert export_reversals_jsonl(path, ()) == 0
    assert path.read_bytes() == b""


def test_single_reversal_line_matches_independent_expectation(tmp_path):
    path = tmp_path / "r.jsonl"
    assert export_reversals_jsonl(path, (_reversal(),)) == 1
    expected = (
        '{"schema_version":2,"record_type":"reversal","index":0,"original_index":7,'
        '"timestamp":"2026-03-04T05:06:07","cause":"void",'
        '"request":{"mti":"0400","wire_hex":"00abcdef5a",'
        '"fields":{"2":"4000000000000002","11":"000001","90":"X"}},'
        '"response":{"mti":"0410","wire_hex":"10ff","fields":{"11":"000001","39":"00"}},'
        '"label":null}\n'
    )
    assert path.read_bytes() == expected.encode("ascii")


def test_index_is_position_and_differs_from_original_index(tmp_path):
    path = tmp_path / "r.jsonl"
    items = (_reversal(original_index=10), _reversal(original_index=3), _reversal(original_index=99))
    assert export_reversals_jsonl(path, items) == 3
    lines = _lines(path)
    assert [line["index"] for line in lines] == [0, 1, 2]
    assert [line["original_index"] for line in lines] == [10, 3, 99]


def test_order_of_the_tuple_is_kept(tmp_path):
    path = tmp_path / "r.jsonl"
    items = tuple(_reversal(original_index=n, cause=c) for n, c in [(5, "void"), (1, "timeout")])
    export_reversals_jsonl(path, items)
    assert [line["original_index"] for line in _lines(path)] == [5, 1]


def test_mixed_causes_real_reversals_round_trip(tmp_path):
    items = _mixed()
    path = tmp_path / "r.jsonl"
    assert export_reversals_jsonl(path, items) == len(items)
    lines = _lines(path)
    assert len(lines) == len(items)
    for position, (line, item) in enumerate(zip(lines, items, strict=True)):
        assert line["index"] == position
        assert line["original_index"] == item.original_index
        assert line["cause"] == item.cause
        assert line["request"]["wire_hex"] == item.request_wire.hex()
        assert line["response"]["wire_hex"] == item.response_wire.hex()
        assert line["request"]["fields"] == {str(k): v for k, v in sorted(item.request.fields.items())}
        assert line["label"] is None
    assert {line["cause"] for line in lines} == {"void", "timeout"}


def test_file_bytes_are_compact_ascii_lf_terminated(tmp_path):
    path = tmp_path / "r.jsonl"
    export_reversals_jsonl(path, (_reversal(), _reversal()))
    data = path.read_bytes()
    assert b"\r" not in data
    assert data.endswith(b"\n") and data.count(b"\n") == 2
    data.decode("ascii")
    assert b": " not in data and b", " not in data


def test_return_value_is_the_number_of_lines(tmp_path):
    path = tmp_path / "r.jsonl"
    assert export_reversals_jsonl(path, tuple(_reversal() for _ in range(4))) == 4


def test_accepts_str_path_and_overwrite_true_replaces(tmp_path):
    path = tmp_path / "r.jsonl"
    path.write_bytes(b"viejo\n")
    assert export_reversals_jsonl(str(path), (_reversal(),), overwrite=True) == 1
    assert len(_lines(path)) == 1


def test_arguments_are_not_modified(tmp_path):
    items = (_reversal(), _reversal(original_index=1))
    before = copy.deepcopy(items)
    export_reversals_jsonl(tmp_path / "r.jsonl", items)
    assert items == before


# --- validación ---

_Lookalike = namedtuple(
    "_Lookalike",
    "original_index timestamp cause request response request_wire response_wire",
)


@dataclasses.dataclass(frozen=True)
class _SubReversal(ReversalRecord):
    pass


def _lookalike():
    base = _reversal()
    return _Lookalike(**dataclasses.asdict(base) | {"request": base.request, "response": base.response})


@pytest.mark.parametrize(
    "bad",
    [
        None,
        [],
        [_reversal()],
        iter(()),
        "abc",
        {"a": 1},
        (_reversal(), None),
        (_reversal(), "x"),
        (_reversal(), {"original_index": 1}),
        (_lookalike(),),
        (_SubReversal(**dataclasses.asdict(_reversal()) | {
            "request": _reversal().request,
            "response": _reversal().response,
        }),),
    ],
    ids=lambda v: type(v).__name__,
)
def test_invalid_reversals(tmp_path, bad):
    path = tmp_path / "r.jsonl"
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(path, bad)
    assert info.value.parameter == "reversals"
    _no_leftovers(tmp_path)


def test_a_batch_record_is_not_a_reversal(tmp_path):
    records = generate_batch(1, 2, datetime(2026, 3, 2))
    assert type(records[0]) is BatchRecord
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "r.jsonl", records)
    assert info.value.parameter == "reversals"
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "r.jsonl", (records[0],))
    assert info.value.parameter == "reversals"
    _no_leftovers(tmp_path)


def test_a_tuple_subclass_is_rejected(tmp_path):
    class _T(tuple):
        pass

    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "r.jsonl", _T())
    assert info.value.parameter == "reversals"


@pytest.mark.parametrize("bad", [None, 1, "", b"x", 1.5, ["a"]], ids=repr)
def test_invalid_path(tmp_path, bad):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(bad, (_reversal(),))
    assert info.value.parameter == "path"
    _no_leftovers(tmp_path)


@pytest.mark.parametrize("bad", [None, 0, 1, "True", 1.0], ids=repr)
def test_invalid_overwrite(tmp_path, bad):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "r.jsonl", (_reversal(),), overwrite=bad)
    assert info.value.parameter == "overwrite"
    _no_leftovers(tmp_path)


def test_missing_parent_directory(tmp_path):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "no" / "r.jsonl", (_reversal(),))
    assert info.value.parameter == "path"
    _no_leftovers(tmp_path)


def test_existing_destination_without_overwrite_is_kept(tmp_path):
    path = tmp_path / "r.jsonl"
    path.write_bytes(b"previo\n")
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(path, (_reversal(),))
    assert info.value.parameter == "path"
    assert path.read_bytes() == b"previo\n"
    assert [p.name for p in tmp_path.iterdir()] == ["r.jsonl"]


def test_directory_as_destination_is_rejected_even_with_overwrite(tmp_path):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path, (_reversal(),), overwrite=True)
    assert info.value.parameter == "path"


def test_reversals_error_wins_over_path_and_overwrite_errors(tmp_path):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(None, [], overwrite="no")
    assert info.value.parameter == "reversals"


def test_path_error_wins_over_overwrite_error(tmp_path):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(None, (_reversal(),), overwrite="no")
    assert info.value.parameter == "path"


def test_path_error_wins_over_unserializable_value(tmp_path):
    bad = _reversal(cause=object())
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "no" / "r.jsonl", (bad,))
    assert info.value.parameter == "path"
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(None, (bad,))
    assert info.value.parameter == "path"


def test_overwrite_error_wins_over_unserializable_value(tmp_path):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "r.jsonl", (_reversal(cause=object()),), overwrite=1)
    assert info.value.parameter == "overwrite"
    _no_leftovers(tmp_path)


def test_existing_destination_error_wins_over_unserializable_value(tmp_path):
    path = tmp_path / "r.jsonl"
    path.write_bytes(b"previo\n")
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(path, (_reversal(cause=object()),))
    assert info.value.parameter == "path"
    assert path.read_bytes() == b"previo\n"


# --- errores del colaborador y atomicidad ---


def test_unserializable_value_is_reported_as_records_and_leaves_nothing(tmp_path):
    items = (_reversal(), _reversal(cause=123 + 0j), _reversal())
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "r.jsonl", items)
    assert info.value.parameter == "records"
    _no_leftovers(tmp_path)


def test_unserializable_value_keeps_previous_destination_with_overwrite(tmp_path):
    path = tmp_path / "r.jsonl"
    path.write_bytes(b"previo\n")
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(path, (_reversal(), _reversal(cause=object())), overwrite=True)
    assert info.value.parameter == "records"
    assert path.read_bytes() == b"previo\n"
    assert [p.name for p in tmp_path.iterdir()] == ["r.jsonl"]


def test_io_error_has_no_parameter_and_leaves_nothing(tmp_path, monkeypatch):
    def failing_replace(source, destination):
        raise OSError("fallo simulado")

    monkeypatch.setattr(os, "replace", failing_replace)
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "r.jsonl", (_reversal(),))
    assert info.value.parameter is None
    _no_leftovers(tmp_path)
