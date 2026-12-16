"""DEF-002: ``reversal_to_dict`` valida la coherencia de la respuesta con ``ExportError``."""

import dataclasses
from datetime import datetime

import pytest

from iso8583sim.domain.reversals import ReversalRecord
from iso8583sim.features.codec import Message
from iso8583sim.features.export import ExportError
from iso8583sim.shared import Iso8583SimError
from iso8583sim.usecases.export_reversals import export_reversals_jsonl, reversal_to_dict

_ROW1 = "response y response_wire deben ser los dos None o ninguno"
_ROW2 = "el esquema 2 solo describe reversos con respuesta"


def _rec(response=True, wire=True):
    return ReversalRecord(
        original_index=3,
        timestamp=datetime(2026, 3, 4, 5, 6, 7),
        cause="void",
        request=Message("0400", {11: "000001", 2: "4000000000000002"}),
        response=Message("0410", {39: "00", 11: "000001"}) if response else None,
        request_wire=b"\x00\xab",
        response_wire=b"\x10\xff" if wire else None,
    )


def _call(record, schema):
    return reversal_to_dict(record, 0, schema_version=schema)


@pytest.mark.parametrize("schema", [2, 3])
@pytest.mark.parametrize("response,wire", [(True, False), (False, True)])
def test_row1_incoherent_record(schema, response, wire):
    with pytest.raises(ExportError) as caught:
        _call(_rec(response, wire), schema)
    assert str(caught.value) == _ROW1
    assert caught.value.parameter == "reversal"
    assert isinstance(caught.value, Iso8583SimError)


def test_row2_schema2_without_response():
    with pytest.raises(ExportError) as caught:
        _call(_rec(False, False), 2)
    assert str(caught.value) == _ROW2
    assert caught.value.parameter == "reversal"
    assert isinstance(caught.value, Iso8583SimError)


def test_default_schema_is_2():
    with pytest.raises(ExportError, match=_ROW2):
        reversal_to_dict(_rec(False, False), 0)


def test_row1_wins_over_row2_when_both_apply():
    with pytest.raises(ExportError) as caught:
        _call(_rec(False, True), 2)
    assert str(caught.value) == _ROW1


def test_schema3_without_response_gives_none():
    result = _call(_rec(False, False), 3)
    assert result["response"] is None
    assert result["schema_version"] == 3


def test_record_with_response_same_output():
    record = _rec()
    v2 = _call(record, 2)
    assert v2["response"] == {
        "mti": "0410",
        "wire_hex": "10ff",
        "fields": {"11": "000001", "39": "00"},
    }
    assert list(v2) == [
        "schema_version", "record_type", "index", "original_index", "timestamp",
        "cause", "request", "response", "label",
    ]  # fmt: skip
    v3 = reversal_to_dict(record, 0, schema_version=3, retry_of=None)
    assert v3["response"] == v2["response"]
    assert v3["retry_of"] is None


def test_record_not_modified():
    for record in (_rec(), _rec(False, False), _rec(True, False), _rec(False, True)):
        before = dataclasses.replace(record)
        for schema in (2, 3):
            try:
                _call(record, schema)
            except ExportError:
                pass
        assert record == before
        assert record.response is before.response
        assert record.response_wire == before.response_wire


@pytest.mark.parametrize("schema", [2, 3])
@pytest.mark.parametrize("response,wire", [(True, False), (False, True)])
def test_export_incoherent_fails_without_files(tmp_path, schema, response, wire):
    path = tmp_path / "out.jsonl"
    record = _rec(response, wire)
    if schema == 2 and not response:
        expected = "reversals"  # la fila 3 de la exportación gana antes de escribir
    else:
        expected = "reversal"
    with pytest.raises(ExportError) as caught:
        export_reversals_jsonl(path, (record,), schema_version=schema)
    assert caught.value.parameter == expected
    assert list(tmp_path.iterdir()) == []


def test_export_schema2_without_response_and_without_wire(tmp_path):
    with pytest.raises(ExportError) as caught:
        export_reversals_jsonl(tmp_path / "o.jsonl", (_rec(False, False),))
    assert caught.value.parameter == "reversals"
    assert list(tmp_path.iterdir()) == []
