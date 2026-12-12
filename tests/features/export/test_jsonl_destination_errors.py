"""Pruebas de la validación del destino de ``write_jsonl`` (spec 020, DEF-001 casos 5 y 6)."""

from pathlib import Path

import pytest

from iso8583sim.features.export import ExportError, write_jsonl


@pytest.mark.parametrize("wrap", [str, Path])
def test_nul_is_rejected(tmp_path, wrap):
    path = wrap(str(tmp_path / "a\x00b.jsonl"))
    with pytest.raises(ExportError) as info:
        write_jsonl(path, [{"a": 1}])
    assert info.value.parameter == "path"
    assert str(info.value) == "path no puede contener el carácter NUL"
    assert list(tmp_path.iterdir()) == []


def test_nul_in_a_bare_name_is_rejected(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ExportError, match="NUL"):
        write_jsonl("\x00", [])
    assert list(tmp_path.iterdir()) == []


def test_long_name_is_an_export_error_with_cause(tmp_path):
    path = tmp_path / ("x" * 300)
    with pytest.raises(ExportError) as info:
        write_jsonl(path, [{"a": 1}])
    assert info.value.parameter == "path"
    assert str(info.value).startswith("path no es utilizable: ")
    assert isinstance(info.value.__cause__, OSError)
    assert list(tmp_path.iterdir()) == []


def test_long_name_as_str(tmp_path):
    with pytest.raises(ExportError) as info:
        write_jsonl(str(tmp_path / ("y" * 300)), [])
    assert info.value.parameter == "path"
    assert isinstance(info.value.__cause__, OSError)


def test_overwrite_type_is_still_validated_first(tmp_path):
    with pytest.raises(ExportError) as info:
        write_jsonl(str(tmp_path / "a\x00b"), [], overwrite="no")
    assert info.value.parameter == "overwrite"
    with pytest.raises(ExportError) as info:
        write_jsonl(tmp_path / ("x" * 300), [], overwrite=1)
    assert info.value.parameter == "overwrite"


def test_path_type_is_still_validated_before_nul(tmp_path):
    with pytest.raises(ExportError, match="str o un Path"):
        write_jsonl(b"a\x00b", [])


def test_existing_checks_unchanged(tmp_path):
    with pytest.raises(ExportError, match="padre"):
        write_jsonl(tmp_path / "no" / "f.jsonl", [])
    existing = tmp_path / "e.jsonl"
    existing.write_text("x")
    with pytest.raises(ExportError, match="ya existe"):
        write_jsonl(existing, [])
    assert write_jsonl(existing, [{"a": 1}], overwrite=True) == 1
