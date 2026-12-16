"""Exportación de reversos a JSONL, esquema 3 (reintentos): enlaces, validación y su orden."""

import dataclasses
import json
from datetime import datetime

import pytest

from iso8583sim.usecases.batch import generate_batch
from iso8583sim.usecases.export_reversals import export_reversals_jsonl, reversal_to_dict
from iso8583sim.domain.reversals import ReversalRecord
from iso8583sim.usecases.reversals import generate_reversals
from iso8583sim.features.codec import Message
from iso8583sim.features.export import ExportError

_KEYS_V2 = [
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
_KEYS_V3 = [
    "schema_version",
    "record_type",
    "index",
    "original_index",
    "timestamp",
    "cause",
    "retry_of",
    "request",
    "response",
    "label",
]


def _rec(original_index=7, cause="void", response=True, **changes):
    """Registro armado a mano; los bytes son arbitrarios."""
    base = ReversalRecord(
        original_index=original_index,
        timestamp=datetime(2026, 3, 4, 5, 6, 7),
        cause=cause,
        request=Message("0400", {11: "000001", 2: "4000000000000002", 90: "X"}),
        response=Message("0410", {39: "00", 11: "000001"}) if response else None,
        request_wire=b"\x00\xab\xcd\xefZ",
        response_wire=b"\x10\xff" if response else None,
    )
    return dataclasses.replace(base, **changes)


def _lines(path):
    data = path.read_bytes()
    assert data == b"" or data.endswith(b"\n")
    return [json.loads(line) for line in data.split(b"\n")[:-1]]


def _real():
    """Reversos reales con cadenas de 1, 2 y 3 reintentos, void y timeouts sin reintento."""
    for seed in range(1, 60):
        records = generate_batch(seed, 200, datetime(2026, 3, 2))
        result = generate_reversals(records, seed, 300, 400, 500)
        causes = {item.cause for item in result}
        lengths = set()
        for item in result:
            if item.cause == "retry":
                lengths.add(sum(1 for o in result if o.original_index == item.original_index) - 1)
        timeouts_plain = any(
            item.cause == "timeout" and item.response is not None for item in result
        )
        if causes == {"void", "timeout", "retry"} and lengths >= {1, 2, 3} and timeouts_plain:
            return result
    raise AssertionError("no se encontró un lote con todos los casos")


def _chain(original_index=5, retries=2):
    """0400 sin respuesta seguido de ``retries`` 0401 (el último con respuesta)."""
    items = [_rec(original_index, "timeout", response=False)]
    for number in range(1, retries + 1):
        items.append(_rec(original_index, "retry", response=number == retries))
    return items


def _expected_retry_of(items):
    """Cálculo independiente: el índice de la posición anterior si es reintento."""
    return [pos - 1 if item.cause == "retry" else None for pos, item in enumerate(items)]


def _export(tmp_path, items, **kwargs):
    path = tmp_path / "out.jsonl"
    count = export_reversals_jsonl(path, tuple(items), schema_version=3, **kwargs)
    return count, _lines(path)


def _nothing_left(tmp_path):
    assert list(tmp_path.iterdir()) == []


# --- reversal_to_dict ---


def test_v3_dict_keys_order_and_values():
    item = _rec(cause="retry")
    result = reversal_to_dict(item, 4, schema_version=3, retry_of=3)
    assert list(result) == _KEYS_V3
    assert result["schema_version"] == 3 and type(result["schema_version"]) is int
    assert result["record_type"] == "reversal"
    assert result["index"] == 4 and result["original_index"] == 7
    assert result["timestamp"] == "2026-03-04T05:06:07"
    assert result["cause"] == "retry"
    assert result["retry_of"] == 3
    assert result["label"] is None
    assert result["request"] == {
        "mti": "0400",
        "wire_hex": "00abcdef5a",
        "fields": {"2": "4000000000000002", "11": "000001", "90": "X"},
    }
    assert list(result["request"]["fields"]) == ["2", "11", "90"]
    assert result["response"]["wire_hex"] == "10ff"


def test_v3_retry_of_is_taken_as_is_and_none_is_null():
    assert reversal_to_dict(_rec(), 0, schema_version=3)["retry_of"] is None
    # reversal_to_dict no calcula retry_of: lo copia aunque cause sea void
    assert reversal_to_dict(_rec(cause="void"), 0, schema_version=3, retry_of=9)["retry_of"] == 9


def test_v3_response_null_only_when_response_is_none():
    assert reversal_to_dict(_rec(response=False), 0, schema_version=3)["response"] is None
    assert reversal_to_dict(_rec(response=True), 0, schema_version=3)["response"] is not None


def test_v3_response_null_does_not_depend_on_cause():
    for cause in ("void", "timeout", "retry"):
        assert reversal_to_dict(_rec(cause=cause, response=False), 0, schema_version=3)[
            "response"
        ] is None


def test_default_dict_is_schema_2_without_retry_of():
    result = reversal_to_dict(_rec(), 2)
    assert list(result) == _KEYS_V2
    assert result["schema_version"] == 2 and "retry_of" not in result
    assert reversal_to_dict(_rec(), 2, schema_version=2) == result


def test_v3_dict_does_not_modify_the_record():
    item = _rec(cause="retry")
    before = dataclasses.replace(item)
    reversal_to_dict(item, 1, schema_version=3, retry_of=0)
    assert item == before


def test_v3_dict_wire_hex_is_not_re_encoded():
    item = _rec(request_wire=b"\xff\x00\x01", response_wire=b"\xaa")
    result = reversal_to_dict(item, 0, schema_version=3)
    assert result["request"]["wire_hex"] == "ff0001"
    assert result["response"]["wire_hex"] == "aa"


# --- archivo, esquema 3 ---


def test_v3_chains_of_1_2_3_independent_expectation(tmp_path):
    items = []
    items.append(_rec(1, "void"))
    items += _chain(4, 1)
    items += _chain(9, 2)
    items.append(_rec(12, "timeout"))
    items += _chain(20, 3)
    items.append(_rec(30, "void"))
    count, lines = _export(tmp_path, items)
    assert count == len(items) == len(lines)
    assert [line["retry_of"] for line in lines] == _expected_retry_of(items)
    assert [line["retry_of"] for line in lines] == [
        None, None, 1, None, 3, 4, None, None, 7, 8, 9, None,
    ]
    assert [line["index"] for line in lines] == list(range(len(items)))
    assert [line["original_index"] for line in lines] == [1, 4, 4, 9, 9, 9, 12, 20, 20, 20, 20, 30]


def test_v3_index_original_index_and_retry_of_all_differ(tmp_path):
    items = [_rec(50, "void"), _rec(60, "void")] + _chain(70, 2)
    _, lines = _export(tmp_path, items)
    last = lines[-1]
    assert (last["index"], last["original_index"], last["retry_of"]) == (3 + 1, 70, 3)
    assert len({last["index"], last["original_index"], last["retry_of"]}) == 3


def test_v3_retry_of_points_to_previous_not_to_the_root(tmp_path):
    _, lines = _export(tmp_path, _chain(5, 3))
    assert [line["retry_of"] for line in lines] == [None, 0, 1, 2]


def test_v3_all_lines_have_the_same_ten_keys_in_order(tmp_path):
    items = [_rec(1, "void")] + _chain(3, 2)
    _, lines = _export(tmp_path, items)
    for line in lines:
        assert list(line) == _KEYS_V3
        assert line["schema_version"] == 3 and type(line["schema_version"]) is int


def test_v3_response_is_null_in_the_file_only_without_response(tmp_path):
    items = _chain(3, 3)
    _, lines = _export(tmp_path, items)
    assert [line["response"] is None for line in lines] == [True, True, True, False]
    assert lines[3]["response"]["mti"] == "0410"


def test_v3_file_bytes_exact_for_a_retry_line(tmp_path):
    item = _rec(7, "retry", response=False, request_wire=b"\x01\x02", request=Message("0401", {11: "1"}))
    path = tmp_path / "x.jsonl"
    export_reversals_jsonl(path, (_rec(7, "timeout", response=False), item), schema_version=3)
    second = path.read_bytes().split(b"\n")[1]
    assert second == (
        b'{"schema_version":3,"record_type":"reversal","index":1,"original_index":7,'
        b'"timestamp":"2026-03-04T05:06:07","cause":"retry","retry_of":0,'
        b'"request":{"mti":"0401","wire_hex":"0102","fields":{"11":"1"}},"response":null,"label":null}'
    )
    assert path.read_bytes().endswith(b"\n")


def test_v3_real_data_round_trip(tmp_path):
    result = _real()
    assert any(item.original_index != pos for pos, item in enumerate(result))
    count, lines = _export(tmp_path, result)
    assert count == len(result)
    assert [line["retry_of"] for line in lines] == _expected_retry_of(result)
    for line, item in zip(lines, result, strict=True):
        assert line["cause"] == item.cause
        assert line["original_index"] == item.original_index
        assert line["request"]["wire_hex"] == item.request_wire.hex()
        if item.response is None:
            assert line["response"] is None
        else:
            assert line["response"]["wire_hex"] == item.response_wire.hex()
    assert {line["cause"] for line in lines} == {"void", "timeout", "retry"}


def test_v3_real_data_without_retries_has_uniform_keys_and_null_links(tmp_path):
    records = generate_batch(3, 40, datetime(2026, 3, 2))
    result = generate_reversals(records, 5, 300, 300)
    _, lines = _export(tmp_path, result)
    assert all(list(line) == _KEYS_V3 and line["retry_of"] is None for line in lines)


def test_v3_empty_tuple_creates_empty_file(tmp_path):
    count, lines = _export(tmp_path, [])
    assert (count, lines) == (0, [])
    assert (tmp_path / "out.jsonl").read_bytes() == b""


def test_v3_cut_tuple_containing_the_whole_chain_is_valid(tmp_path):
    result = _real()
    start = next(pos for pos, item in enumerate(result) if item.cause == "timeout" and pos + 1 < len(result) and result[pos + 1].cause == "retry")
    cut = result[start:]
    _, lines = _export(tmp_path, cut)
    assert lines[0]["index"] == 0 and lines[0]["retry_of"] is None
    assert lines[1]["retry_of"] == 0
    assert [line["retry_of"] for line in lines] == _expected_retry_of(cut)


def test_v3_cut_ending_in_the_middle_of_a_chain_is_valid(tmp_path):
    items = _chain(5, 3)[:2]
    _, lines = _export(tmp_path, items)
    assert [line["retry_of"] for line in lines] == [None, 0]
    assert lines[-1]["response"] is None


def test_v3_does_not_require_a_response_nor_a_following_retry(tmp_path):
    _, lines = _export(tmp_path, [_rec(1, "timeout", response=False), _rec(2, "void")])
    assert lines[0]["response"] is None and lines[1]["retry_of"] is None


def test_v3_does_not_check_the_cause_of_the_predecessor(tmp_path):
    _, lines = _export(tmp_path, [_rec(5, "void"), _rec(5, "retry")])
    assert lines[1]["retry_of"] == 0


def test_v3_arguments_are_not_modified(tmp_path):
    items = tuple(_chain(5, 2))
    snapshot = tuple(dataclasses.replace(item) for item in items)
    export_reversals_jsonl(tmp_path / "o.jsonl", items, schema_version=3)
    assert items == snapshot


# --- esquema 2 ---


def test_schema_2_bytes_unchanged_for_hand_built_records(tmp_path):
    path = tmp_path / "a.jsonl"
    count = export_reversals_jsonl(path, (_rec(7, "void"),))
    assert count == 1
    assert path.read_bytes() == (
        b'{"schema_version":2,"record_type":"reversal","index":0,"original_index":7,'
        b'"timestamp":"2026-03-04T05:06:07","cause":"void",'
        b'"request":{"mti":"0400","wire_hex":"00abcdef5a","fields":{"2":"4000000000000002","11":"000001","90":"X"}},'
        b'"response":{"mti":"0410","wire_hex":"10ff","fields":{"11":"000001","39":"00"}},"label":null}\n'
    )


def test_schema_2_explicit_equals_default(tmp_path):
    items = tuple(_real())
    items = tuple(item for item in items if item.response is not None)
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    export_reversals_jsonl(a, items)
    export_reversals_jsonl(b, items, schema_version=2)
    assert a.read_bytes() == b.read_bytes()
    assert all(list(line) == _KEYS_V2 for line in _lines(a))


def test_schema_2_does_not_check_retry_links(tmp_path):
    path = tmp_path / "a.jsonl"
    export_reversals_jsonl(path, (_rec(1, "retry"),))
    line = _lines(path)[0]
    assert line["cause"] == "retry" and "retry_of" not in line


def test_schema_2_empty_tuple_is_valid(tmp_path):
    assert export_reversals_jsonl(tmp_path / "e.jsonl", ()) == 0


def test_schema_2_rejects_a_missing_response_in_any_position(tmp_path):
    for items in (
        [_rec(1, response=False), _rec(2)],
        [_rec(1), _rec(2, response=False)],
        [_rec(1), _rec(2, response=False), _rec(3)],
    ):
        with pytest.raises(ExportError) as info:
            export_reversals_jsonl(tmp_path / "a.jsonl", tuple(items))
        assert info.value.parameter == "reversals"
        _nothing_left(tmp_path)


def test_schema_2_rejects_real_data_with_retries(tmp_path):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "a.jsonl", _real(), schema_version=2)
    assert info.value.parameter == "reversals"
    _nothing_left(tmp_path)


# --- fila 1 ---


@pytest.mark.parametrize(
    "bad",
    [
        None,
        [],
        [_rec()],
        "x",
        (None,),
        (_rec(), None),
        (object(),),
        (dataclasses.asdict(_rec()),),
    ],
)
@pytest.mark.parametrize("version", [2, 3])
def test_row1_invalid_reversals(tmp_path, bad, version):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "a.jsonl", bad, schema_version=version)
    assert info.value.parameter == "reversals"
    _nothing_left(tmp_path)


def test_row1_tuple_subclass_and_record_subclass_rejected(tmp_path):
    class Tup(tuple):
        pass

    @dataclasses.dataclass(frozen=True)
    class Sub(ReversalRecord):
        pass

    item = _rec()
    sub = Sub(**{f.name: getattr(item, f.name) for f in dataclasses.fields(item)})
    for bad in (Tup((item,)), (sub,)):
        with pytest.raises(ExportError) as info:
            export_reversals_jsonl(tmp_path / "a.jsonl", bad, schema_version=3)
        assert info.value.parameter == "reversals"


def test_row1_object_with_same_attributes_rejected(tmp_path):
    from collections import namedtuple

    Fake = namedtuple(
        "Fake",
        "original_index timestamp cause request response request_wire response_wire",
    )
    item = _rec()
    fake = Fake(*(getattr(item, f.name) for f in dataclasses.fields(item)))
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "a.jsonl", (fake,), schema_version=3)
    assert info.value.parameter == "reversals"


# --- fila 2 ---


@pytest.mark.parametrize("bad", [1, 0, 4, -3, True, False, 2.0, 3.0, "3", "2", None, b"3", (3,)])
def test_row2_invalid_schema_version(tmp_path, bad):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "a.jsonl", (_rec(),), schema_version=bad)
    assert info.value.parameter == "schema_version"
    _nothing_left(tmp_path)


def test_row2_schema_version_is_keyword_only(tmp_path):
    with pytest.raises(TypeError):
        export_reversals_jsonl(tmp_path / "a.jsonl", (_rec(),), False, 3)


def test_row2_valid_values_are_2_and_3(tmp_path):
    assert export_reversals_jsonl(tmp_path / "a.jsonl", (_rec(),), schema_version=2) == 1
    assert export_reversals_jsonl(tmp_path / "b.jsonl", (_rec(),), schema_version=3) == 1


# --- fila 3, esquema 3 ---


def _reject_v3(tmp_path, items):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "a.jsonl", tuple(items), schema_version=3)
    assert info.value.parameter == "reversals"
    _nothing_left(tmp_path)


def test_row3_cut_starting_at_a_retry_is_rejected_and_complete_cut_is_valid(tmp_path):
    chain = _chain(5, 3)
    _reject_v3(tmp_path, chain[1:])
    assert _export(tmp_path, chain)[0] == 4


def test_row3_retry_at_position_0_with_same_original_last(tmp_path):
    _reject_v3(tmp_path, [_rec(5, "retry"), _rec(8, "void"), _rec(5, "timeout", response=False)])


def test_row3_retry_after_a_lower_original_index(tmp_path):
    _reject_v3(tmp_path, [_rec(3, "void"), _rec(5, "retry")])


def test_row3_retry_after_a_higher_original_index(tmp_path):
    _reject_v3(tmp_path, [_rec(9, "void"), _rec(5, "retry")])


def test_row3_retry_whose_same_original_predecessor_is_not_adjacent(tmp_path):
    _reject_v3(tmp_path, [_rec(5, "timeout", response=False), _rec(6, "void"), _rec(5, "retry")])


def test_row3_second_retry_with_broken_link_is_rejected(tmp_path):
    chain = _chain(5, 3)
    chain.insert(2, _rec(9, "void"))
    _reject_v3(tmp_path, chain)


def test_row3_a_non_retry_without_predecessor_is_valid(tmp_path):
    assert _export(tmp_path, [_rec(5, "timeout", response=False), _rec(9, "void")])[0] == 2


def test_row3_only_cause_retry_is_looked_at(tmp_path):
    # mismo original_index no adyacente, pero la causa no es retry: válido
    items = [_rec(5, "void"), _rec(6, "void"), _rec(5, "timeout")]
    assert _export(tmp_path, items)[0] == 3


def test_row3_rejection_does_not_touch_an_existing_destination(tmp_path):
    target = tmp_path / "a.jsonl"
    target.write_bytes(b"previo\n")
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(target, (_rec(5, "retry"),), overwrite=True, schema_version=3)
    assert info.value.parameter == "reversals"
    assert target.read_bytes() == b"previo\n"
    assert [p.name for p in tmp_path.iterdir()] == ["a.jsonl"]


# --- orden de la validación (dos filas inválidas a la vez) ---


def test_order_1_over_2(tmp_path):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "a.jsonl", [_rec()], schema_version=9)
    assert info.value.parameter == "reversals"


def test_order_2_over_3_both_schemas_content(tmp_path):
    # contenido inválido para el esquema 2 (sin respuesta) y para el 3 (reintento suelto)
    bad = (_rec(5, "retry", response=False),)
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(tmp_path / "a.jsonl", bad, schema_version=4)
    assert info.value.parameter == "schema_version"
    _nothing_left(tmp_path)


def test_order_3_over_4_invalid_path(tmp_path):
    bad = (_rec(5, "retry", response=False),)
    for version in (2, 3):
        with pytest.raises(ExportError) as info:
            export_reversals_jsonl(123, bad, schema_version=version)
        assert info.value.parameter == "reversals"


def test_order_3_over_5_invalid_overwrite(tmp_path):
    bad = (_rec(5, "retry", response=False),)
    for version in (2, 3):
        with pytest.raises(ExportError) as info:
            export_reversals_jsonl(tmp_path / "a.jsonl", bad, overwrite="si", schema_version=version)
        assert info.value.parameter == "reversals"


def test_order_3_over_6_missing_parent(tmp_path):
    bad = (_rec(5, "retry", response=False),)
    for version in (2, 3):
        with pytest.raises(ExportError) as info:
            export_reversals_jsonl(tmp_path / "no" / "a.jsonl", bad, schema_version=version)
        assert info.value.parameter == "reversals"


def test_order_3_over_7_existing_destination(tmp_path):
    target = tmp_path / "a.jsonl"
    target.write_bytes(b"previo\n")
    bad = (_rec(5, "retry", response=False),)
    for version in (2, 3):
        with pytest.raises(ExportError) as info:
            export_reversals_jsonl(target, bad, schema_version=version)
        assert info.value.parameter == "reversals"
    assert target.read_bytes() == b"previo\n"


def test_order_3_over_unserializable_value(tmp_path):
    cases = (
        (2, (_rec(5, response=False, cause=object()),)),
        (3, (_rec(5, "retry"), _rec(6, cause=object()))),
    )
    for version, bad in cases:
        with pytest.raises(ExportError) as info:
            export_reversals_jsonl(tmp_path / "a.jsonl", bad, schema_version=version)
        assert info.value.parameter == "reversals"
        _nothing_left(tmp_path)


def test_order_2_over_path_error(tmp_path):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(123, (_rec(),), schema_version=5)
    assert info.value.parameter == "schema_version"


# --- filas 4 a 7 (las de write_jsonl) con esquema 3 ---


def test_path_errors_with_schema_3(tmp_path):
    items = tuple(_chain(5, 2))
    for kwargs, parameter in (
        ({"path": 5}, "path"),
        ({"path": ""}, "path"),
        ({"path": tmp_path / "no" / "a.jsonl"}, "path"),
        ({"path": tmp_path / "a.jsonl", "overwrite": 1}, "overwrite"),
    ):
        args = dict(path=tmp_path / "a.jsonl", overwrite=False)
        args.update(kwargs)
        with pytest.raises(ExportError) as info:
            export_reversals_jsonl(args["path"], items, args["overwrite"], schema_version=3)
        assert info.value.parameter == parameter
    _nothing_left(tmp_path)


def test_path_error_wins_over_overwrite_error_v3(tmp_path):
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(5, (_rec(),), "x", schema_version=3)
    assert info.value.parameter == "path"


def test_existing_destination_without_overwrite_is_kept_v3(tmp_path):
    target = tmp_path / "a.jsonl"
    target.write_bytes(b"previo\n")
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(target, (_rec(),), schema_version=3)
    assert info.value.parameter == "path"
    assert target.read_bytes() == b"previo\n"


def test_overwrite_true_replaces_with_schema_3(tmp_path):
    target = tmp_path / "a.jsonl"
    target.write_bytes(b"previo\n")
    assert export_reversals_jsonl(str(target), (_rec(),), True, schema_version=3) == 1
    assert _lines(tmp_path / "a.jsonl")[0]["schema_version"] == 3
    assert [p.name for p in tmp_path.iterdir()] == ["a.jsonl"]


def test_unserializable_value_is_reported_as_records_v3(tmp_path):
    for version in (2, 3):
        with pytest.raises(ExportError) as info:
            export_reversals_jsonl(
                tmp_path / "a.jsonl", (_rec(cause=object()),), schema_version=version
            )
        assert info.value.parameter == "records"
        _nothing_left(tmp_path)


def test_unserializable_value_keeps_previous_destination_v3(tmp_path):
    target = tmp_path / "a.jsonl"
    target.write_bytes(b"previo\n")
    with pytest.raises(ExportError) as info:
        export_reversals_jsonl(target, (_rec(cause=object()),), True, schema_version=3)
    assert info.value.parameter == "records"
    assert target.read_bytes() == b"previo\n"
    assert [p.name for p in tmp_path.iterdir()] == ["a.jsonl"]
