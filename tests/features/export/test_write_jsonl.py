"""write_jsonl: formato de salida, validacion ordenada, atomicidad y garantias de fallo."""

import collections
import os
from pathlib import Path

import pytest

from iso8583sim.features import export as export_pkg
from iso8583sim.features.export import ExportError, write_jsonl
from iso8583sim.features.export import jsonl as jsonl_module


def _leftovers(directory: Path) -> list[str]:
    return sorted(entry.name for entry in directory.iterdir())


# --- API publica -------------------------------------------------------------------------


def test_public_api() -> None:
    assert export_pkg.write_jsonl is write_jsonl
    assert export_pkg.ExportError is ExportError
    assert issubclass(ExportError, Exception)


def test_export_error_carries_parameter() -> None:
    assert ExportError("x").parameter is None
    assert ExportError("x", parameter="path").parameter == "path"


# --- formato -----------------------------------------------------------------------------


def test_writes_one_compact_line_per_record_and_returns_count(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    count = write_jsonl(target, [{"a": 1, "b": [1, 2]}, {"c": None, "d": "x y"}])
    assert count == 2
    assert target.read_bytes() == b'{"a":1,"b":[1,2]}\n{"c":null,"d":"x y"}\n'


def test_last_line_ends_with_newline_and_no_carriage_return(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    write_jsonl(target, [{"k": "v"}, {"k": "w"}, {"k": "z"}])
    data = target.read_bytes()
    assert data.endswith(b"\n")
    assert b"\r" not in data
    assert data.count(b"\n") == 3


def test_key_order_is_insertion_order_not_alphabetical(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    write_jsonl(target, [{"z": 1, "a": 2, "m": {"y": 1, "b": 2}}])
    assert target.read_bytes() == b'{"z":1,"a":2,"m":{"y":1,"b":2}}\n'


def test_non_ascii_is_escaped_and_file_is_ascii(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    accent = chr(0xE9)
    astral = chr(0x1F600)
    write_jsonl(target, [{"v": accent + astral}])
    data = target.read_bytes()
    assert data == b'{"v":"\\u00e9\\ud83d\\ude00"}\n'
    data.decode("ascii")


def test_accepts_any_iterable_and_consumes_it_once(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    pulled = []

    def source():
        for number in range(3):
            pulled.append(number)
            yield {"n": number}

    assert write_jsonl(target, source()) == 3
    assert pulled == [0, 1, 2]
    assert target.read_bytes() == b'{"n":0}\n{"n":1}\n{"n":2}\n'


def test_accepts_str_and_path_destinations(tmp_path: Path) -> None:
    write_jsonl(str(tmp_path / "a.jsonl"), [{"a": 1}])
    write_jsonl(tmp_path / "b.jsonl", [{"a": 1}])
    assert (tmp_path / "a.jsonl").read_bytes() == (tmp_path / "b.jsonl").read_bytes()
    assert _leftovers(tmp_path) == ["a.jsonl", "b.jsonl"]


def test_success_leaves_no_part_file(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    write_jsonl(target, [{"a": 1}])
    assert _leftovers(tmp_path) == ["out.jsonl"]


def test_stale_part_file_is_replaced(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    (tmp_path / "out.jsonl.part").write_bytes(b"basura vieja\n" * 50)
    write_jsonl(target, [{"a": 1}])
    assert target.read_bytes() == b'{"a":1}\n'
    assert _leftovers(tmp_path) == ["out.jsonl"]


def test_stale_part_file_is_removed_on_failure(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    (tmp_path / "out.jsonl.part").write_bytes(b"basura vieja\n")
    with pytest.raises(ExportError):
        write_jsonl(target, [{"a": 1}, "no es dict"])
    assert _leftovers(tmp_path) == []


# --- validacion --------------------------------------------------------------------------


@pytest.mark.parametrize("bad_path", [123, None, b"x.jsonl", 1.5, ["x"]])
def test_path_must_be_str_or_path(tmp_path: Path, bad_path: object) -> None:
    with pytest.raises(ExportError) as info:
        write_jsonl(bad_path, [{"a": 1}])  # type: ignore[arg-type]
    assert info.value.parameter == "path"


def test_empty_str_path_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ExportError) as info:
        write_jsonl("", [{"a": 1}])
    assert info.value.parameter == "path"


@pytest.mark.parametrize("bad", [1, 0, "True", None])
def test_overwrite_must_be_exact_bool(tmp_path: Path, bad: object) -> None:
    target = tmp_path / "out.jsonl"
    with pytest.raises(ExportError) as info:
        write_jsonl(target, [{"a": 1}], overwrite=bad)  # type: ignore[arg-type]
    assert info.value.parameter == "overwrite"
    assert _leftovers(tmp_path) == []


def test_missing_parent_directory_is_rejected_and_not_created(tmp_path: Path) -> None:
    target = tmp_path / "no_existe" / "out.jsonl"
    with pytest.raises(ExportError) as info:
        write_jsonl(target, [{"a": 1}])
    assert info.value.parameter == "path"
    assert _leftovers(tmp_path) == []


def test_parent_that_is_a_file_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "archivo").write_bytes(b"x")
    with pytest.raises(ExportError) as info:
        write_jsonl(tmp_path / "archivo" / "out.jsonl", [{"a": 1}])
    assert info.value.parameter == "path"


def test_existing_destination_without_overwrite_is_rejected_and_kept(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    target.write_bytes(b"previo\n")
    with pytest.raises(ExportError) as info:
        write_jsonl(target, [{"a": 1}])
    assert info.value.parameter == "path"
    assert target.read_bytes() == b"previo\n"
    assert _leftovers(tmp_path) == ["out.jsonl"]


def test_explicit_overwrite_false_also_rejects_existing(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    target.write_bytes(b"previo\n")
    with pytest.raises(ExportError) as info:
        write_jsonl(target, [{"a": 1}], overwrite=False)
    assert info.value.parameter == "path"
    assert target.read_bytes() == b"previo\n"


def test_overwrite_true_replaces_existing_regular_file(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    target.write_bytes(b"previo\n" * 10)
    assert write_jsonl(target, [{"a": 1}], overwrite=True) == 1
    assert target.read_bytes() == b'{"a":1}\n'
    assert _leftovers(tmp_path) == ["out.jsonl"]


def test_overwrite_true_still_rejects_a_directory_destination(tmp_path: Path) -> None:
    target = tmp_path / "carpeta"
    target.mkdir()
    with pytest.raises(ExportError) as info:
        write_jsonl(target, [{"a": 1}], overwrite=True)
    assert info.value.parameter == "path"
    assert _leftovers(tmp_path) == ["carpeta"]


def test_overwrite_true_on_missing_destination_creates_it(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    assert write_jsonl(target, [{"a": 1}], overwrite=True) == 1
    assert target.read_bytes() == b'{"a":1}\n'


def test_validation_order_path_type_before_overwrite() -> None:
    with pytest.raises(ExportError) as info:
        write_jsonl(123, [{"a": 1}], overwrite=1)  # type: ignore[arg-type]
    assert info.value.parameter == "path"


def test_validation_order_overwrite_before_missing_parent(tmp_path: Path) -> None:
    with pytest.raises(ExportError) as info:
        write_jsonl(tmp_path / "nada" / "out.jsonl", [{"a": 1}], overwrite=1)  # type: ignore[arg-type]
    assert info.value.parameter == "overwrite"


def test_invalid_path_is_reported_before_consuming_records(tmp_path: Path) -> None:
    pulled = []

    def source():
        pulled.append(1)
        yield {"a": 1}

    with pytest.raises(ExportError):
        write_jsonl(tmp_path / "nada" / "out.jsonl", source())
    assert pulled == []


def test_non_iterable_records_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ExportError) as info:
        write_jsonl(tmp_path / "out.jsonl", 42)  # type: ignore[arg-type]
    assert info.value.parameter == "records"
    assert _leftovers(tmp_path) == []


# --- fallos durante la escritura ---------------------------------------------------------


class _DictSubclass(dict):
    pass


@pytest.mark.parametrize(
    "bad",
    [
        ["lista"],
        "texto",
        None,
        7,
        _DictSubclass(a=1),
        collections.OrderedDict(a=1),
    ],
)
def test_non_exact_dict_record_is_rejected(tmp_path: Path, bad: object) -> None:
    target = tmp_path / "out.jsonl"
    with pytest.raises(ExportError) as info:
        write_jsonl(target, [{"ok": 1}, bad])  # type: ignore[list-item]
    assert info.value.parameter == "records"
    assert _leftovers(tmp_path) == []


@pytest.mark.parametrize(
    "bad_value",
    [object(), {1, 2}, b"bytes", float("nan"), float("inf"), float("-inf"), (lambda: 1)],
)
def test_unserializable_record_is_rejected(tmp_path: Path, bad_value: object) -> None:
    target = tmp_path / "out.jsonl"
    with pytest.raises(ExportError) as info:
        write_jsonl(target, [{"ok": 1}, {"bad": bad_value}])
    assert info.value.parameter == "records"
    assert _leftovers(tmp_path) == []


def test_circular_record_is_rejected(tmp_path: Path) -> None:
    loop: dict = {}
    loop["self"] = loop
    with pytest.raises(ExportError) as info:
        write_jsonl(tmp_path / "out.jsonl", [loop])
    assert info.value.parameter == "records"
    assert _leftovers(tmp_path) == []


def test_failure_keeps_previous_file_intact_with_overwrite(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    target.write_bytes(b"previo\n" * 5)
    with pytest.raises(ExportError):
        write_jsonl(target, [{"a": 1}, {"a": 2}, {"bad": float("nan")}], overwrite=True)
    assert target.read_bytes() == b"previo\n" * 5
    assert _leftovers(tmp_path) == ["out.jsonl"]


def test_failure_on_first_record_leaves_nothing(tmp_path: Path) -> None:
    with pytest.raises(ExportError):
        write_jsonl(tmp_path / "out.jsonl", ["no dict"])  # type: ignore[list-item]
    assert _leftovers(tmp_path) == []


class _Boom(Exception):
    pass


def test_generator_exception_propagates_unchanged_and_cleans_up(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    error = _Boom("falla del generador")

    def source():
        yield {"a": 1}
        yield {"a": 2}
        raise error

    with pytest.raises(_Boom) as info:
        write_jsonl(target, source())
    assert info.value is error
    assert _leftovers(tmp_path) == []


def test_generator_exception_keeps_previous_file_with_overwrite(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    target.write_bytes(b"previo\n")

    def source():
        yield {"a": 1}
        raise ValueError("del generador")

    with pytest.raises(ValueError, match="del generador"):
        write_jsonl(target, source(), overwrite=True)
    assert target.read_bytes() == b"previo\n"
    assert _leftovers(tmp_path) == ["out.jsonl"]


def test_oserror_raised_by_the_source_is_not_wrapped(tmp_path: Path) -> None:
    error = OSError("del generador")

    def source():
        yield {"a": 1}
        raise error

    with pytest.raises(OSError) as info:
        write_jsonl(tmp_path / "out.jsonl", source())
    assert info.value is error
    assert not isinstance(info.value, ExportError)
    assert _leftovers(tmp_path) == []


def test_oserror_opening_part_file_becomes_export_error(tmp_path: Path) -> None:
    target = tmp_path / "out.jsonl"
    (tmp_path / "out.jsonl.part").mkdir()
    with pytest.raises(ExportError) as info:
        write_jsonl(target, [{"a": 1}])
    assert info.value.parameter is None
    assert isinstance(info.value.__cause__, OSError)
    assert _leftovers(tmp_path) == ["out.jsonl.part"]


def test_oserror_on_replace_becomes_export_error_and_cleans_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "out.jsonl"
    target.write_bytes(b"previo\n")
    cause = OSError("replace fallido")

    def failing_replace(src: object, dst: object) -> None:
        raise cause

    monkeypatch.setattr(jsonl_module.os, "replace", failing_replace)
    with pytest.raises(ExportError) as info:
        write_jsonl(target, [{"a": 1}], overwrite=True)
    assert info.value.parameter is None
    assert info.value.__cause__ is cause
    assert target.read_bytes() == b"previo\n"
    assert _leftovers(tmp_path) == ["out.jsonl"]


def test_oserror_on_write_becomes_export_error_and_cleans_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "out.jsonl"
    real_open = open
    cause = OSError("disco lleno")

    class _FailingHandle:
        def __init__(self, handle) -> None:
            self._handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *exc: object) -> None:
            self._handle.close()

        def write(self, text: str) -> int:
            raise cause

    def fake_open(path, *args, **kwargs):
        return _FailingHandle(real_open(path, *args, **kwargs))

    monkeypatch.setattr("builtins.open", fake_open)
    with pytest.raises(ExportError) as info:
        write_jsonl(target, [{"a": 1}])
    monkeypatch.undo()
    assert info.value.parameter is None
    assert info.value.__cause__ is cause
    assert _leftovers(tmp_path) == []


def test_no_part_when_oserror_happens_after_data_was_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "out.jsonl"
    seen_part_during_replace = []

    def failing_replace(src: object, dst: object) -> None:
        seen_part_during_replace.append(Path(str(src)).read_bytes())
        raise OSError("falla al renombrar")

    monkeypatch.setattr(jsonl_module.os, "replace", failing_replace)
    with pytest.raises(ExportError):
        write_jsonl(target, [{"a": 1}, {"a": 2}])
    assert seen_part_during_replace == [b'{"a":1}\n{"a":2}\n']
    assert _leftovers(tmp_path) == []


def test_destination_is_written_through_part_and_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "out.jsonl"
    calls = []
    real_replace = os.replace

    def spy(src: object, dst: object) -> None:
        calls.append((Path(str(src)).name, Path(str(dst)).name, target.exists()))
        real_replace(src, dst)

    monkeypatch.setattr(jsonl_module.os, "replace", spy)
    write_jsonl(target, [{"a": 1}])
    assert calls == [("out.jsonl.part", "out.jsonl", False)]
