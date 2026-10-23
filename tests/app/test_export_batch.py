"""export_batch_jsonl y record_to_dict: formato de linea, validacion y composicion."""

import dataclasses
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from iso8583sim.app import export as app_export
from iso8583sim.app.batch import BatchRecord, generate_batch
from iso8583sim.app.export import SCHEMA_VERSION, export_batch_jsonl, record_to_dict
from iso8583sim.features.codec import Message, decode
from iso8583sim.features.export import ExportError

SEED = 4242
START = datetime(2026, 12, 29)  # la ventana de 5 dias cruza de ano


@pytest.fixture(scope="module")
def batch() -> tuple[BatchRecord, ...]:
    return generate_batch(SEED, 30, START, days=5)


def _hand_record(
    timestamp: datetime,
    request_fields: dict[int, str],
    response_fields: dict[int, str],
    request_wire: bytes = b"\x01\xab",
    response_wire: bytes = b"\xff\x00\x0f",
) -> BatchRecord:
    base = generate_batch(1, 1, START)[0]
    transaction = dataclasses.replace(base.transaction, timestamp=timestamp)
    return BatchRecord(
        transaction,
        Message("0200", request_fields),
        Message("0210", response_fields),
        request_wire,
        response_wire,
    )


def _lines(path: Path) -> list[str]:
    return path.read_bytes().decode("ascii").split("\n")


# --- API ---------------------------------------------------------------------------------


def test_schema_version_is_one() -> None:
    assert SCHEMA_VERSION == 1
    assert type(SCHEMA_VERSION) is int


def test_export_error_is_importable_from_the_feature_package() -> None:
    assert issubclass(ExportError, Exception)


# --- formato de linea (contrato literal) -------------------------------------------------


def test_line_matches_the_literal_contract(tmp_path: Path) -> None:
    record = _hand_record(
        datetime(2027, 1, 2, 3, 4, 5),
        {11: "000001", 2: "4111", 100: "x"},
        {39: "00", 3: "000000"},
    )
    target = tmp_path / "out.jsonl"
    assert export_batch_jsonl(target, (record,)) == 1
    expected = (
        '{"schema_version":1,"index":0,"timestamp":"2027-01-02T03:04:05",'
        '"request":{"mti":"0200","wire_hex":"01ab","fields":{"2":"4111","11":"000001","100":"x"}},'
        '"response":{"mti":"0210","wire_hex":"ff000f","fields":{"3":"000000","39":"00"}},'
        '"label":null}\n'
    )
    assert target.read_bytes() == expected.encode("ascii")


def test_top_level_keys_are_in_contract_order(batch: tuple[BatchRecord, ...]) -> None:
    data = record_to_dict(batch[0], 0)
    assert list(data) == ["schema_version", "index", "timestamp", "request", "response", "label"]
    assert list(data["request"]) == ["mti", "wire_hex", "fields"]
    assert list(data["response"]) == ["mti", "wire_hex", "fields"]


def test_de_keys_are_numeric_ascending_not_lexicographic() -> None:
    record = _hand_record(
        datetime(2026, 1, 1),
        {100: "c", 11: "b", 2: "a", 39: "d"},
        {100: "c", 11: "b", 2: "a"},
    )
    data = record_to_dict(record, 0)
    assert list(data["request"]["fields"]) == ["2", "11", "39", "100"]
    assert list(data["response"]["fields"]) == ["2", "11", "100"]


def test_de_keys_have_no_leading_zeros_and_values_are_the_field_text() -> None:
    record = _hand_record(datetime(2026, 1, 1), {2: "0123", 4: "000000001000"}, {2: "0123"})
    fields = record_to_dict(record, 0)["request"]["fields"]
    assert fields == {"2": "0123", "4": "000000001000"}


def test_wire_hex_is_lowercase_without_prefix() -> None:
    record = _hand_record(
        datetime(2026, 1, 1), {2: "1"}, {2: "1"}, request_wire=b"\xab\xcd\xef\x0a", response_wire=b"\x00"
    )
    data = record_to_dict(record, 0)
    assert data["request"]["wire_hex"] == "abcdef0a"
    assert data["response"]["wire_hex"] == "00"


def test_mti_and_wire_come_from_the_matching_message() -> None:
    record = _hand_record(
        datetime(2026, 1, 1), {2: "1"}, {2: "2"}, request_wire=b"\x11", response_wire=b"\x22"
    )
    data = record_to_dict(record, 0)
    assert (data["request"]["mti"], data["request"]["wire_hex"]) == ("0200", "11")
    assert (data["response"]["mti"], data["response"]["wire_hex"]) == ("0210", "22")
    assert data["request"]["fields"] == {"2": "1"}
    assert data["response"]["fields"] == {"2": "2"}


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (datetime(2026, 3, 2, 4, 5, 6), "2026-03-02T04:05:06"),
        (datetime(987, 1, 2, 3, 4, 5), "0987-01-02T03:04:05"),
        (datetime(2026, 12, 31, 23, 59, 59, 999999), "2026-12-31T23:59:59"),
        (datetime(2026, 7, 8, 9, 10, 11, tzinfo=timezone.utc), "2026-07-08T09:10:11"),
    ],
)
def test_timestamp_is_full_date_without_zone_or_fraction(moment: datetime, expected: str) -> None:
    record = _hand_record(moment, {2: "1"}, {2: "1"})
    assert record_to_dict(record, 0)["timestamp"] == expected


def test_label_is_null_and_schema_version_is_the_integer_one(batch: tuple[BatchRecord, ...]) -> None:
    data = record_to_dict(batch[0], 3)
    assert data["label"] is None
    assert data["schema_version"] == 1 and type(data["schema_version"]) is int
    assert data["index"] == 3 and type(data["index"]) is int


def test_year_is_not_added_to_de_13() -> None:
    record = _hand_record(datetime(2026, 5, 6), {13: "0506"}, {13: "0506"})
    assert record_to_dict(record, 0)["request"]["fields"]["13"] == "0506"


def test_non_ascii_field_text_is_escaped_in_the_file(tmp_path: Path) -> None:
    accent = chr(0xE9)
    record = _hand_record(datetime(2026, 1, 1), {43: "a" + accent}, {43: "b"})
    target = tmp_path / "out.jsonl"
    export_batch_jsonl(target, (record,))
    text = target.read_bytes().decode("ascii")
    assert "\\u00e9" in text
    assert json.loads(text)["request"]["fields"]["43"] == "a" + accent


# --- lote completo -----------------------------------------------------------------------


def test_exports_one_line_per_transaction_in_order_with_zero_based_index(
    tmp_path: Path, batch: tuple[BatchRecord, ...]
) -> None:
    target = tmp_path / "lote.jsonl"
    assert export_batch_jsonl(target, batch) == len(batch)
    lines = _lines(target)
    assert lines[-1] == ""
    assert len(lines) == len(batch) + 1
    for index, (line, record) in enumerate(zip(lines, batch, strict=False)):
        parsed = json.loads(line)
        assert parsed["index"] == index
        assert parsed["timestamp"] == record.transaction.timestamp.strftime("%Y-%m-%dT%H:%M:%S")
        assert parsed["request"]["fields"] == {
            str(de): value for de, value in sorted(record.request.fields.items())
        }
        assert parsed["response"]["fields"] == {
            str(de): value for de, value in sorted(record.response.fields.items())
        }


def test_exported_wire_decodes_back_to_the_exported_fields(
    tmp_path: Path, batch: tuple[BatchRecord, ...]
) -> None:
    target = tmp_path / "lote.jsonl"
    export_batch_jsonl(target, batch)
    for line in _lines(target)[:-1]:
        parsed = json.loads(line)
        for side in ("request", "response"):
            message = decode(bytes.fromhex(parsed[side]["wire_hex"]))
            assert message.mti == parsed[side]["mti"]
            assert {str(de): v for de, v in message.fields.items()} == parsed[side]["fields"]


def test_batch_crossing_a_year_boundary_keeps_both_years(
    tmp_path: Path, batch: tuple[BatchRecord, ...]
) -> None:
    target = tmp_path / "lote.jsonl"
    export_batch_jsonl(target, batch)
    years = {json.loads(line)["timestamp"][:4] for line in _lines(target)[:-1]}
    assert years == {"2026", "2027"}


def test_single_record_batch(tmp_path: Path, batch: tuple[BatchRecord, ...]) -> None:
    target = tmp_path / "uno.jsonl"
    assert export_batch_jsonl(target, batch[:1]) == 1
    assert len(_lines(target)) == 2


def test_same_batch_exports_identical_bytes(tmp_path: Path, batch: tuple[BatchRecord, ...]) -> None:
    export_batch_jsonl(tmp_path / "a.jsonl", batch)
    export_batch_jsonl(tmp_path / "b.jsonl", generate_batch(SEED, 30, START, days=5))
    assert (tmp_path / "a.jsonl").read_bytes() == (tmp_path / "b.jsonl").read_bytes()


def test_does_not_regenerate_it_exports_what_it_receives(tmp_path: Path) -> None:
    record = _hand_record(datetime(2026, 1, 1), {2: "zzz"}, {2: "yyy"})
    target = tmp_path / "out.jsonl"
    export_batch_jsonl(target, (record, record))
    first, second = (json.loads(line) for line in _lines(target)[:-1])
    assert first["request"]["fields"] == {"2": "zzz"}
    assert (first["index"], second["index"]) == (0, 1)
    assert dict(first, index=0) == dict(second, index=0)


def test_path_may_be_str_or_path(tmp_path: Path, batch: tuple[BatchRecord, ...]) -> None:
    export_batch_jsonl(str(tmp_path / "a.jsonl"), batch[:2])
    export_batch_jsonl(tmp_path / "b.jsonl", batch[:2])
    assert (tmp_path / "a.jsonl").read_bytes() == (tmp_path / "b.jsonl").read_bytes()


# --- validacion --------------------------------------------------------------------------


class _RecordSubclass(BatchRecord):
    pass


class _TupleSubclass(tuple):
    pass


def test_empty_batch_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ExportError) as info:
        export_batch_jsonl(tmp_path / "out.jsonl", ())
    assert info.value.parameter == "records"
    assert list(tmp_path.iterdir()) == []


def test_records_must_be_an_exact_tuple(tmp_path: Path, batch: tuple[BatchRecord, ...]) -> None:
    for bad in (list(batch[:2]), _TupleSubclass(batch[:2]), iter(batch[:2]), batch[0], None, "x"):
        with pytest.raises(ExportError) as info:
            export_batch_jsonl(tmp_path / "out.jsonl", bad)  # type: ignore[arg-type]
        assert info.value.parameter == "records"
    assert list(tmp_path.iterdir()) == []


def test_every_element_must_be_a_batch_record(tmp_path: Path, batch: tuple[BatchRecord, ...]) -> None:
    for bad in (batch[0].transaction, {"a": 1}, None, batch[0].request):
        with pytest.raises(ExportError) as info:
            export_batch_jsonl(tmp_path / "out.jsonl", (batch[0], bad, batch[1]))  # type: ignore[arg-type]
        assert info.value.parameter == "records"
    assert list(tmp_path.iterdir()) == []


def test_batch_record_subclass_is_rejected(tmp_path: Path, batch: tuple[BatchRecord, ...]) -> None:
    base = batch[0]
    sub = _RecordSubclass(
        base.transaction, base.request, base.response, base.request_wire, base.response_wire
    )
    with pytest.raises(ExportError) as info:
        export_batch_jsonl(tmp_path / "out.jsonl", (sub,))
    assert info.value.parameter == "records"


def test_records_are_validated_before_path(tmp_path: Path) -> None:
    with pytest.raises(ExportError) as info:
        export_batch_jsonl(123, ())  # type: ignore[arg-type]
    assert info.value.parameter == "records"


def test_valid_records_with_bad_path_reports_path(batch: tuple[BatchRecord, ...]) -> None:
    with pytest.raises(ExportError) as info:
        export_batch_jsonl(123, batch[:1])  # type: ignore[arg-type]
    assert info.value.parameter == "path"


def test_overwrite_must_be_exact_bool(tmp_path: Path, batch: tuple[BatchRecord, ...]) -> None:
    with pytest.raises(ExportError) as info:
        export_batch_jsonl(tmp_path / "out.jsonl", batch[:1], overwrite=1)  # type: ignore[arg-type]
    assert info.value.parameter == "overwrite"
    assert list(tmp_path.iterdir()) == []


def test_existing_destination_is_kept_unless_overwrite(
    tmp_path: Path, batch: tuple[BatchRecord, ...]
) -> None:
    target = tmp_path / "out.jsonl"
    target.write_bytes(b"previo\n")
    with pytest.raises(ExportError) as info:
        export_batch_jsonl(target, batch[:2])
    assert info.value.parameter == "path"
    assert target.read_bytes() == b"previo\n"
    assert export_batch_jsonl(target, batch[:2], overwrite=True) == 2
    assert len(_lines(target)) == 3
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["out.jsonl"]


def test_missing_parent_is_rejected(tmp_path: Path, batch: tuple[BatchRecord, ...]) -> None:
    with pytest.raises(ExportError) as info:
        export_batch_jsonl(tmp_path / "nada" / "out.jsonl", batch[:1])
    assert info.value.parameter == "path"
    assert list(tmp_path.iterdir()) == []


def test_unserializable_field_value_fails_without_leaving_files(tmp_path: Path) -> None:
    record = _hand_record(datetime(2026, 1, 1), {2: "1"}, {2: "1"})
    broken = dataclasses.replace(record, request=Message("0200", {2: object()}))  # type: ignore[dict-item]
    target = tmp_path / "out.jsonl"
    with pytest.raises(ExportError) as info:
        export_batch_jsonl(target, (record, broken))
    assert info.value.parameter == "records"
    assert list(tmp_path.iterdir()) == []


def test_export_uses_the_feature_writer(
    tmp_path: Path, batch: tuple[BatchRecord, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = {}

    def fake_write(path: object, records: object, overwrite: bool = False) -> int:
        seen["path"] = path
        seen["overwrite"] = overwrite
        seen["records"] = list(records)  # type: ignore[call-overload]
        return 99

    monkeypatch.setattr(app_export, "write_jsonl", fake_write)
    assert export_batch_jsonl(tmp_path / "x.jsonl", batch[:2], overwrite=True) == 99
    assert seen["overwrite"] is True
    assert [item["index"] for item in seen["records"]] == [0, 1]
