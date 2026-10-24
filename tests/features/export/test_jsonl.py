"""Pruebas de ``write_jsonl``: formato de línea, validación en orden y garantías de fallo."""

import os
from collections import OrderedDict
from pathlib import Path

import pytest

from iso8583sim.features.export import ExportError, write_jsonl


def _part(destination: Path) -> Path:
    return destination.with_name(destination.name + ".part")


def _only_files(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir())


# --- formato -------------------------------------------------------------------------------


def test_export_error_is_an_exception_with_optional_parameter():
    assert issubclass(ExportError, Exception)
    assert ExportError("x").parameter is None
    assert ExportError("x", parameter="path").parameter == "path"


def test_writes_one_compact_line_per_record_and_returns_the_count(tmp_path):
    dest = tmp_path / "out.jsonl"
    count = write_jsonl(dest, [{"a": 1, "b": "x"}, {"c": [1, 2], "d": None}])
    assert count == 2
    assert dest.read_bytes() == b'{"a":1,"b":"x"}\n{"c":[1,2],"d":null}\n'


def test_every_line_ends_in_lf_including_the_last_and_never_cr(tmp_path):
    dest = tmp_path / "out.jsonl"
    write_jsonl(dest, [{"n": i} for i in range(5)])
    raw = dest.read_bytes()
    assert raw.endswith(b"}\n")
    assert b"\r" not in raw
    assert raw.count(b"\n") == 5


def test_keys_keep_insertion_order_and_are_not_sorted(tmp_path):
    dest = tmp_path / "out.jsonl"
    write_jsonl(dest, [{"b": 1, "a": 2, "c": {"z": 1, "y": 2}}])
    assert dest.read_bytes() == b'{"b":1,"a":2,"c":{"z":1,"y":2}}\n'


def test_non_ascii_characters_are_escaped(tmp_path):
    dest = tmp_path / "out.jsonl"
    accented = chr(0xE9)
    write_jsonl(dest, [{"s": "a" + accented + "b"}])
    raw = dest.read_bytes()
    assert all(byte < 0x80 for byte in raw)
    assert raw == b'{"s":"a' + chr(92).encode() + b'u00e9b"}\n'


def test_astral_character_is_escaped_as_a_surrogate_pair(tmp_path):
    dest = tmp_path / "out.jsonl"
    write_jsonl(dest, [{"s": chr(0x1F600)}])
    raw = dest.read_bytes()
    assert all(byte < 0x80 for byte in raw)
    assert raw == b'{"s":"' + chr(92).encode() + b"ud83d" + chr(92).encode() + b'ude00"}\n'


def test_accepts_str_and_path_destinations(tmp_path):
    as_path = tmp_path / "a.jsonl"
    as_str = str(tmp_path / "b.jsonl")
    assert write_jsonl(as_path, [{"k": 1}]) == 1
    assert write_jsonl(as_str, [{"k": 1}]) == 1
    assert as_path.read_bytes() == Path(as_str).read_bytes()


def test_accepts_any_iterable_and_consumes_it_once(tmp_path):
    produced = []

    def gen():
        for i in range(3):
            produced.append(i)
            yield {"i": i}

    dest = tmp_path / "out.jsonl"
    assert write_jsonl(dest, gen()) == 3
    assert produced == [0, 1, 2]
    assert write_jsonl(tmp_path / "b.jsonl", iter([{"i": 1}])) == 1
    assert write_jsonl(tmp_path / "c.jsonl", ({"i": i} for i in range(2))) == 2


def test_successful_write_leaves_no_part_file(tmp_path):
    dest = tmp_path / "out.jsonl"
    write_jsonl(dest, [{"a": 1}])
    assert _only_files(tmp_path) == ["out.jsonl"]


def test_a_stale_part_file_is_replaced_on_success(tmp_path):
    dest = tmp_path / "out.jsonl"
    _part(dest).write_bytes(b"basura vieja con mucho mas contenido que la salida\n" * 10)
    write_jsonl(dest, [{"a": 1}])
    assert dest.read_bytes() == b'{"a":1}\n'
    assert not _part(dest).exists()


# --- atomicidad ----------------------------------------------------------------------------


def test_destination_does_not_exist_until_the_write_completes(tmp_path):
    dest = tmp_path / "out.jsonl"
    seen = []

    def gen():
        yield {"a": 1}
        seen.append((dest.exists(), _part(dest).exists()))
        yield {"a": 2}

    write_jsonl(dest, gen())
    assert seen == [(False, True)]
    assert dest.exists()


def test_overwrite_keeps_the_previous_file_until_the_end(tmp_path):
    dest = tmp_path / "out.jsonl"
    dest.write_bytes(b"previo\n")
    seen = []

    def gen():
        yield {"a": 1}
        seen.append(dest.read_bytes())
        yield {"a": 2}

    write_jsonl(dest, gen(), overwrite=True)
    assert seen == [b"previo\n"]
    assert dest.read_bytes() == b'{"a":1}\n{"a":2}\n'


# --- validación en orden -------------------------------------------------------------------


@pytest.mark.parametrize("bad", [None, 5, 1.5, b"out.jsonl", ["out.jsonl"]])
def test_path_with_a_wrong_type_is_rejected(tmp_path, bad):
    with pytest.raises(ExportError) as info:
        write_jsonl(bad, [{"a": 1}])
    assert info.value.parameter == "path"


def test_empty_string_path_is_rejected(tmp_path):
    with pytest.raises(ExportError) as info:
        write_jsonl("", [{"a": 1}])
    assert info.value.parameter == "path"


@pytest.mark.parametrize("bad", [1, 0, None, "True", 1.0])
def test_overwrite_must_be_an_exact_bool(tmp_path, bad):
    dest = tmp_path / "out.jsonl"
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [{"a": 1}], overwrite=bad)
    assert info.value.parameter == "overwrite"
    assert _only_files(tmp_path) == []


def test_missing_parent_directory_is_rejected_and_not_created(tmp_path):
    dest = tmp_path / "no_existe" / "out.jsonl"
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [{"a": 1}])
    assert info.value.parameter == "path"
    assert not (tmp_path / "no_existe").exists()


def test_existing_destination_is_rejected_by_default_and_left_intact(tmp_path):
    dest = tmp_path / "out.jsonl"
    dest.write_bytes(b"previo\n")
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [{"a": 1}])
    assert info.value.parameter == "path"
    assert dest.read_bytes() == b"previo\n"
    assert _only_files(tmp_path) == ["out.jsonl"]


def test_existing_destination_is_rejected_with_explicit_false(tmp_path):
    dest = tmp_path / "out.jsonl"
    dest.write_bytes(b"previo\n")
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [{"a": 1}], overwrite=False)
    assert info.value.parameter == "path"


def test_overwrite_true_replaces_an_existing_regular_file(tmp_path):
    dest = tmp_path / "out.jsonl"
    dest.write_bytes(b"previo largo largo largo\n")
    assert write_jsonl(dest, [{"a": 1}], overwrite=True) == 1
    assert dest.read_bytes() == b'{"a":1}\n'


def test_destination_that_is_a_directory_is_rejected_even_with_overwrite(tmp_path):
    dest = tmp_path / "out.jsonl"
    dest.mkdir()
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [{"a": 1}], overwrite=True)
    assert info.value.parameter == "path"
    assert dest.is_dir()
    assert not _part(dest).exists()


def test_path_error_wins_over_overwrite_error(tmp_path):
    with pytest.raises(ExportError) as info:
        write_jsonl(None, [{"a": 1}], overwrite=1)
    assert info.value.parameter == "path"


def test_overwrite_error_wins_over_missing_parent(tmp_path):
    dest = tmp_path / "no_existe" / "out.jsonl"
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [{"a": 1}], overwrite=1)
    assert info.value.parameter == "overwrite"


def test_overwrite_error_wins_over_existing_destination(tmp_path):
    dest = tmp_path / "out.jsonl"
    dest.write_bytes(b"previo\n")
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [{"a": 1}], overwrite=0)
    assert info.value.parameter == "overwrite"


def test_path_validation_happens_before_the_records_are_touched(tmp_path):
    consumed = []

    def gen():
        consumed.append(True)
        yield {"a": 1}

    with pytest.raises(ExportError):
        write_jsonl(tmp_path / "no_existe" / "out.jsonl", gen())
    dest = tmp_path / "out.jsonl"
    dest.write_bytes(b"previo\n")
    with pytest.raises(ExportError):
        write_jsonl(dest, gen())
    with pytest.raises(ExportError):
        write_jsonl(dest, gen(), overwrite=1)
    assert consumed == []


# --- fallos durante la escritura -----------------------------------------------------------


def test_non_dict_record_is_rejected_with_the_records_parameter(tmp_path):
    dest = tmp_path / "out.jsonl"
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [{"a": 1}, {"a": 2}, ["no", "dict"]])
    assert info.value.parameter == "records"
    assert _only_files(tmp_path) == []


@pytest.mark.parametrize("bad", [OrderedDict(a=1), "texto", None, 5, (1, 2)])
def test_only_exact_dicts_are_accepted_as_records(tmp_path, bad):
    dest = tmp_path / "out.jsonl"
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [bad])
    assert info.value.parameter == "records"
    assert _only_files(tmp_path) == []


@pytest.mark.parametrize(
    "bad",
    [
        {"x": object()},
        {"x": {1, 2}},
        {"x": b"bytes"},
        {"x": float("nan")},
        {"x": float("inf")},
        {"x": float("-inf")},
        {("t", 1): 1},
    ],
)
def test_unserializable_record_is_rejected_with_the_records_parameter(tmp_path, bad):
    dest = tmp_path / "out.jsonl"
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [{"ok": 1}, bad])
    assert info.value.parameter == "records"
    assert _only_files(tmp_path) == []


def test_circular_record_is_rejected(tmp_path):
    loop: dict = {}
    loop["self"] = loop
    with pytest.raises(ExportError) as info:
        write_jsonl(tmp_path / "out.jsonl", [loop])
    assert info.value.parameter == "records"
    assert _only_files(tmp_path) == []


def test_failure_leaves_a_previous_file_intact_with_overwrite(tmp_path):
    dest = tmp_path / "out.jsonl"
    dest.write_bytes(b"previo\n")
    with pytest.raises(ExportError):
        write_jsonl(dest, [{"a": 1}, {"a": float("nan")}], overwrite=True)
    assert dest.read_bytes() == b"previo\n"
    assert _only_files(tmp_path) == ["out.jsonl"]


def test_failure_removes_a_stale_part_file(tmp_path):
    dest = tmp_path / "out.jsonl"
    _part(dest).write_bytes(b"viejo\n")
    with pytest.raises(ExportError):
        write_jsonl(dest, [{"a": 1}, "no dict"])
    assert _only_files(tmp_path) == []


def test_other_exceptions_from_the_records_propagate_unchanged_and_clean_up(tmp_path):
    dest = tmp_path / "out.jsonl"
    dest.write_bytes(b"previo\n")

    class Boom(Exception):
        pass

    def gen():
        yield {"a": 1}
        raise Boom("desde el generador")

    with pytest.raises(Boom):
        write_jsonl(dest, gen(), overwrite=True)
    assert dest.read_bytes() == b"previo\n"
    assert _only_files(tmp_path) == ["out.jsonl"]


def test_value_error_from_a_generator_is_not_converted(tmp_path):
    def gen():
        yield {"a": 1}
        raise ValueError("mio")

    with pytest.raises(ValueError, match="mio") as info:
        write_jsonl(tmp_path / "out.jsonl", gen())
    assert not isinstance(info.value, ExportError)
    assert _only_files(tmp_path) == []


def test_os_error_on_the_final_rename_becomes_export_error_with_cause(tmp_path, monkeypatch):
    dest = tmp_path / "out.jsonl"
    dest.write_bytes(b"previo\n")
    original = OSError("rename fallido")

    def broken_replace(src, dst):
        raise original

    monkeypatch.setattr(os, "replace", broken_replace)
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [{"a": 1}], overwrite=True)
    assert info.value.parameter is None
    assert info.value.__cause__ is original
    assert dest.read_bytes() == b"previo\n"
    assert _only_files(tmp_path) == ["out.jsonl"]


def test_os_error_while_opening_becomes_export_error_with_cause(tmp_path):
    dest = tmp_path / "out.jsonl"
    _part(dest).mkdir()  # un directorio ocupa el nombre del temporal: abrirlo falla con OSError
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [{"a": 1}])
    assert info.value.parameter is None
    assert isinstance(info.value.__cause__, OSError)
    assert not dest.exists()


def test_os_error_during_a_write_removes_the_partial_file(tmp_path, monkeypatch):
    dest = tmp_path / "out.jsonl"

    def broken_fsync(fd):
        raise OSError("disco lleno")

    monkeypatch.setattr(os, "fsync", broken_fsync)
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [{"a": 1}])
    assert info.value.parameter is None
    assert isinstance(info.value.__cause__, OSError)
    assert _only_files(tmp_path) == []
