"""Pruebas de la exportación del lote: conversión BatchRecord -> dict y archivo JSONL."""

import dataclasses
import json
from collections import namedtuple
from datetime import datetime

import pytest

from iso8583sim.domain.batch import BatchRecord
from iso8583sim.usecases.batch import generate_batch
from iso8583sim.usecases.export import SCHEMA_VERSION, export_batch_jsonl, record_to_dict
from iso8583sim.features.codec import Message, decode
from iso8583sim.features.export import ExportError

START = datetime(2026, 3, 2)


@pytest.fixture(scope="module")
def batch():
    return generate_batch(7, 12, START)


def _lines(path):
    raw = path.read_bytes()
    assert raw.endswith(b"\n")
    return raw[:-1].split(b"\n")


def _hand_made_message(message, wire):
    """Texto JSON esperado de un objeto-mensaje, armado a mano campo a campo."""
    fields = ",".join(f'"{de}":"{message.fields[de]}"' for de in sorted(message.fields))
    return f'{{"mti":"{message.mti}","wire_hex":"{wire.hex()}","fields":{{{fields}}}}}'


# --- record_to_dict ------------------------------------------------------------------------


def test_schema_version_is_one():
    assert SCHEMA_VERSION == 1
    assert type(SCHEMA_VERSION) is int


def test_record_to_dict_has_the_contract_keys_in_order(batch):
    result = record_to_dict(batch[0], 0)
    assert list(result) == ["schema_version", "index", "timestamp", "request", "response", "label"]
    assert list(result["request"]) == ["mti", "wire_hex", "fields"]
    assert list(result["response"]) == ["mti", "wire_hex", "fields"]


def test_record_to_dict_scalar_values(batch):
    result = record_to_dict(batch[3], 41)
    assert result["schema_version"] == 1
    assert result["index"] == 41
    assert result["label"] is None
    assert result["request"]["mti"] == "0200"
    assert result["response"]["mti"] == "0210"


def test_wire_hex_is_the_lowercase_hex_of_the_recorded_bytes(batch):
    assert any(c in "abcdef" for r in batch for c in r.request_wire.hex() + r.response_wire.hex())
    for record in batch:
        result = record_to_dict(record, 0)
        assert result["request"]["wire_hex"] == record.request_wire.hex()
        assert result["response"]["wire_hex"] == record.response_wire.hex()
        assert result["request"]["wire_hex"] == result["request"]["wire_hex"].lower()
        assert result["response"]["wire_hex"] == result["response"]["wire_hex"].lower()
        assert not result["request"]["wire_hex"].startswith("0x")
        assert decode(bytes.fromhex(result["request"]["wire_hex"])) == record.request
        assert decode(bytes.fromhex(result["response"]["wire_hex"])) == record.response


def test_fields_use_decimal_keys_and_the_text_of_each_field(batch):
    for record in batch:
        result = record_to_dict(record, 0)
        assert result["request"]["fields"] == {str(k): v for k, v in record.request.fields.items()}
        assert result["response"]["fields"] == {
            str(k): v for k, v in record.response.fields.items()
        }


def test_fields_come_out_in_ascending_numeric_order_not_lexicographic(batch):
    record = batch[0]
    shuffled = dataclasses.replace(
        record,
        request=Message(record.request.mti, dict(reversed(list(record.request.fields.items())))),
        response=Message(record.response.mti, dict(reversed(list(record.response.fields.items())))),
    )
    result = record_to_dict(shuffled, 0)
    request_keys = list(result["request"]["fields"])
    assert request_keys == [str(k) for k in sorted(record.request.fields)]
    assert request_keys.index("2") < request_keys.index("11")
    assert request_keys.index("3") < request_keys.index("11")
    assert request_keys != sorted(request_keys)
    response_keys = list(result["response"]["fields"])
    assert response_keys == [str(k) for k in sorted(record.response.fields)]
    assert response_keys.index("4") < response_keys.index("11")


def test_timestamp_is_iso_with_a_four_digit_year_and_no_zone(batch):
    for record in batch:
        ts = record.transaction.timestamp
        text = record_to_dict(record, 0)["timestamp"]
        assert text == ts.strftime("%Y-%m-%dT%H:%M:%S")
        assert len(text) == 19
        assert text[4] == "-" and text[10] == "T"


def test_timestamp_carries_the_year_even_when_the_window_crosses_it():
    records = generate_batch(3, 40, datetime(2026, 12, 30), days=4)
    years = {record_to_dict(r, 0)["timestamp"][:4] for r in records}
    assert years == {"2026", "2027"}
    for record in records:
        assert record_to_dict(record, 0)["request"]["fields"]["13"] == (
            record.transaction.timestamp.strftime("%m%d")
        )


def test_timestamp_zero_pads_every_component():
    records = generate_batch(5, 30, datetime(2026, 1, 2), days=1)
    for record in records:
        ts = record.transaction.timestamp
        text = record_to_dict(record, 0)["timestamp"]
        assert text == f"{ts.year}-{ts.month:02d}-{ts.day:02d}T{ts.hour:02d}:{ts.minute:02d}:{ts.second:02d}"
    assert any(r.transaction.timestamp.month < 10 and r.transaction.timestamp.hour < 10 for r in records)


def test_record_to_dict_is_serializable_by_json(batch):
    result = record_to_dict(batch[0], 0)
    assert json.loads(json.dumps(result)) == result


# --- export_batch_jsonl: archivo -----------------------------------------------------------


def test_exports_one_line_per_transaction_and_returns_the_count(tmp_path, batch):
    dest = tmp_path / "lote.jsonl"
    assert export_batch_jsonl(dest, batch) == len(batch)
    assert len(_lines(dest)) == len(batch)


def test_first_line_matches_the_hand_made_text_exactly(tmp_path, batch):
    dest = tmp_path / "lote.jsonl"
    export_batch_jsonl(dest, batch)
    record = batch[0]
    ts = record.transaction.timestamp
    expected = (
        '{"schema_version":1,"index":0,"timestamp":"'
        + f"{ts.year}-{ts.month:02d}-{ts.day:02d}T{ts.hour:02d}:{ts.minute:02d}:{ts.second:02d}"
        + '","request":'
        + _hand_made_message(record.request, record.request_wire)
        + ',"response":'
        + _hand_made_message(record.response, record.response_wire)
        + ',"label":null}'
    )
    assert _lines(dest)[0].decode("ascii") == expected


def test_indexes_are_zero_based_positions_in_the_batch(tmp_path, batch):
    dest = tmp_path / "lote.jsonl"
    export_batch_jsonl(dest, batch)
    parsed = [json.loads(line) for line in _lines(dest)]
    assert [p["index"] for p in parsed] == list(range(len(batch)))
    for position, record in enumerate(batch):
        assert parsed[position]["request"]["wire_hex"] == record.request_wire.hex()
        assert parsed[position]["response"]["wire_hex"] == record.response_wire.hex()


def test_each_line_is_compact_ascii_lf_terminated(tmp_path, batch):
    dest = tmp_path / "lote.jsonl"
    export_batch_jsonl(dest, batch)
    raw = dest.read_bytes()
    assert b"\r" not in raw
    assert all(byte < 0x80 for byte in raw)
    assert raw.count(b"\n") == len(batch)
    for line in _lines(dest):
        assert b'": ' not in line and b", " not in line


def test_single_record_batch(tmp_path):
    one = generate_batch(1, 1, START)
    dest = tmp_path / "uno.jsonl"
    assert export_batch_jsonl(dest, one) == 1
    assert len(_lines(dest)) == 1


def test_export_is_deterministic_and_does_not_regenerate(tmp_path, batch):
    first = tmp_path / "a.jsonl"
    second = tmp_path / "b.jsonl"
    export_batch_jsonl(first, batch)
    export_batch_jsonl(second, batch)
    assert first.read_bytes() == second.read_bytes()


def test_overwrite_flag_is_passed_through(tmp_path, batch):
    dest = tmp_path / "lote.jsonl"
    dest.write_bytes(b"previo\n")
    with pytest.raises(ExportError) as info:
        export_batch_jsonl(dest, batch)
    assert info.value.parameter == "path"
    assert dest.read_bytes() == b"previo\n"
    assert export_batch_jsonl(dest, batch, overwrite=True) == len(batch)
    assert dest.read_bytes() != b"previo\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["lote.jsonl"]


def test_str_path_is_accepted(tmp_path, batch):
    dest = tmp_path / "lote.jsonl"
    assert export_batch_jsonl(str(dest), batch) == len(batch)


def test_invalid_overwrite_and_missing_parent_are_reported(tmp_path, batch):
    with pytest.raises(ExportError) as info:
        export_batch_jsonl(tmp_path / "lote.jsonl", batch, overwrite=1)
    assert info.value.parameter == "overwrite"
    with pytest.raises(ExportError) as info:
        export_batch_jsonl(tmp_path / "x" / "lote.jsonl", batch)
    assert info.value.parameter == "path"
    assert list(tmp_path.iterdir()) == []


# --- export_batch_jsonl: validación de records ---------------------------------------------


def test_empty_tuple_is_rejected(tmp_path):
    dest = tmp_path / "lote.jsonl"
    with pytest.raises(ExportError) as info:
        export_batch_jsonl(dest, ())
    assert info.value.parameter == "records"
    assert list(tmp_path.iterdir()) == []


def test_records_must_be_an_exact_tuple(tmp_path, batch):
    dest = tmp_path / "lote.jsonl"
    Pair = namedtuple("Pair", "a b")
    for bad in (list(batch), Pair(*batch[:2]), (r for r in batch), None, "texto", iter(batch)):
        with pytest.raises(ExportError) as info:
            export_batch_jsonl(dest, bad)
        assert info.value.parameter == "records"
    assert list(tmp_path.iterdir()) == []


def test_every_element_must_be_a_batch_record(tmp_path, batch):
    dest = tmp_path / "lote.jsonl"
    for bad in ({"a": 1}, None, batch[0].transaction, "x"):
        with pytest.raises(ExportError) as info:
            export_batch_jsonl(dest, (batch[0], bad, batch[1]))
        assert info.value.parameter == "records"
    assert list(tmp_path.iterdir()) == []


def test_a_batch_record_subclass_is_not_accepted(tmp_path, batch):
    @dataclasses.dataclass(frozen=True)
    class Sub(BatchRecord):
        pass

    record = batch[0]
    sub = Sub(record.transaction, record.request, record.response, record.request_wire, record.response_wire)
    with pytest.raises(ExportError) as info:
        export_batch_jsonl(tmp_path / "lote.jsonl", (sub,))
    assert info.value.parameter == "records"


def test_records_error_wins_over_path_and_overwrite_errors(tmp_path, batch):
    with pytest.raises(ExportError) as info:
        export_batch_jsonl(None, [], overwrite=1)
    assert info.value.parameter == "records"
    with pytest.raises(ExportError) as info:
        export_batch_jsonl(tmp_path / "x" / "lote.jsonl", (), overwrite=1)
    assert info.value.parameter == "records"
