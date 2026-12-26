"""Pruebas de ``path_mode`` y de la validación del destino en ``write_jsonl`` (spec 032).

En Python 3.13 ``Path.exists`` deja pasar los errores; en 3.14 los esconde. Como el laboratorio
corre en 3.13, el fallo se simula sustituyendo ``Path.stat`` para una sola ruta.
"""

import errno
import os
import stat
import sys
from pathlib import Path

import pytest

from iso8583sim.features import export
from iso8583sim.features.export import ExportError, path_mode, write_jsonl

_REAL_STAT = Path.stat
_NO_SYMLINKS = pytest.mark.skipif(sys.platform == "win32", reason="enlaces simbólicos en Windows")


def _fail_stat_for(monkeypatch, target: Path, code: int) -> None:
    """Hace que ``Path.stat`` falle con ``code`` solo para ``target``."""

    def fake(self, *args, **kwargs):
        if self == target:
            raise OSError(code, os.strerror(code), str(self))
        return _REAL_STAT(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", fake)


def test_public_api():
    assert export.__all__ == ["ExportError", "path_mode", "write_jsonl"]


def test_returns_st_mode_of_a_file_and_of_a_directory(tmp_path):
    file = tmp_path / "f"
    file.write_text("x")
    file_mode = path_mode(file)
    dir_mode = path_mode(tmp_path)
    assert file_mode == file.stat().st_mode
    assert file_mode is not None and stat.S_ISREG(file_mode)
    assert dir_mode is not None and stat.S_ISDIR(dir_mode)


def test_calls_stat_without_arguments(tmp_path, monkeypatch):
    calls = []

    def fake(self, *args, **kwargs):
        calls.append((args, kwargs))
        return _REAL_STAT(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", fake)
    path_mode(tmp_path)
    assert calls == [((), {})]


def test_missing_path_is_none(tmp_path):
    assert path_mode(tmp_path / "no") is None


def test_file_used_as_directory_is_none(tmp_path):
    file = tmp_path / "f"
    file.write_text("x")
    assert path_mode(file / "child") is None


@_NO_SYMLINKS
def test_symlink_loop_is_none(tmp_path):
    (tmp_path / "a").symlink_to(tmp_path / "b")
    (tmp_path / "b").symlink_to(tmp_path / "a")
    assert path_mode(tmp_path / "a") is None


@_NO_SYMLINKS
def test_follows_symlinks_and_broken_link_is_none(tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "ln").symlink_to(tmp_path / "d")
    (tmp_path / "broken").symlink_to(tmp_path / "gone")
    mode = path_mode(tmp_path / "ln")
    assert mode is not None and stat.S_ISDIR(mode)
    assert path_mode(tmp_path / "broken") is None


@pytest.mark.parametrize("code", [errno.ENOENT, errno.ENOTDIR, errno.ELOOP])
def test_the_three_missing_errors_give_none(tmp_path, monkeypatch, code):
    target = tmp_path / "t"
    _fail_stat_for(monkeypatch, target, code)
    assert path_mode(target) is None


@pytest.mark.parametrize("code", [errno.EACCES, errno.ENAMETOOLONG, errno.EIO, errno.EPERM])
def test_other_errors_propagate_unchanged(tmp_path, monkeypatch, code):
    target = tmp_path / "t"
    _fail_stat_for(monkeypatch, target, code)
    with pytest.raises(OSError) as info:
        path_mode(target)
    assert info.value.errno == code


def test_oserror_without_errno_propagates(tmp_path, monkeypatch):
    target = tmp_path / "t"

    def fake(self, *args, **kwargs):
        if self == target:
            raise OSError("sin errno")
        return _REAL_STAT(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", fake)
    with pytest.raises(OSError, match="sin errno"):
        path_mode(target)


# --- validación en write_jsonl -------------------------------------------------------------


def test_unusable_destination_is_reported_as_such_not_as_missing(tmp_path, monkeypatch):
    dest = tmp_path / "out.jsonl"
    _fail_stat_for(monkeypatch, dest, errno.EACCES)
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [{"a": 1}])
    assert info.value.parameter == "path"
    assert str(info.value).startswith("path no es utilizable: ")
    assert isinstance(info.value.__cause__, OSError)
    assert info.value.__cause__.errno == errno.EACCES
    assert list(tmp_path.iterdir()) == []


def test_unusable_parent_is_reported_as_such_not_as_missing(tmp_path, monkeypatch):
    sub = tmp_path / "sub"
    sub.mkdir()
    _fail_stat_for(monkeypatch, sub, errno.EACCES)
    with pytest.raises(ExportError) as info:
        write_jsonl(sub / "out.jsonl", [{"a": 1}])
    assert str(info.value).startswith("path no es utilizable: ")
    assert isinstance(info.value.__cause__, OSError)
    assert list(sub.iterdir()) == []


def test_unusable_when_only_the_destination_fails_and_parent_is_fine(tmp_path, monkeypatch):
    dest = tmp_path / "out.jsonl"
    dest.write_text("viejo")
    _fail_stat_for(monkeypatch, dest, errno.ENAMETOOLONG)
    with pytest.raises(ExportError, match="no es utilizable"):
        write_jsonl(dest, [{"a": 1}], overwrite=True)
    assert dest.read_text() == "viejo"


def test_missing_parent_message(tmp_path):
    with pytest.raises(ExportError) as info:
        write_jsonl(tmp_path / "no" / "out.jsonl", [])
    assert str(info.value) == "el directorio padre de path no existe"
    assert info.value.parameter == "path"


def test_parent_that_is_a_file_is_a_missing_parent(tmp_path):
    file = tmp_path / "f"
    file.write_text("x")
    with pytest.raises(ExportError) as info:
        write_jsonl(file / "out.jsonl", [])
    assert str(info.value) == "el directorio padre de path no existe"
    assert file.read_text() == "x"


def test_parent_given_as_a_file_itself_with_a_regular_parent_dir(tmp_path):
    file = tmp_path / "f"
    file.write_text("x")
    with pytest.raises(ExportError, match="padre"):
        write_jsonl(file / "x" / "out.jsonl", [])


_EXISTS = "el destino ya existe (y no se puede o no se debe sobrescribir)"


def test_existing_file_without_overwrite_is_rejected(tmp_path):
    dest = tmp_path / "out.jsonl"
    dest.write_text("viejo")
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [{"a": 1}])
    assert str(info.value) == _EXISTS
    assert dest.read_text() == "viejo"


def test_existing_file_with_overwrite_is_replaced(tmp_path):
    dest = tmp_path / "out.jsonl"
    dest.write_text("viejo")
    assert write_jsonl(dest, [{"a": 1}], overwrite=True) == 1
    assert dest.read_bytes() == b'{"a":1}\n'


@pytest.mark.parametrize("overwrite", [False, True])
def test_existing_directory_is_never_overwritten(tmp_path, overwrite):
    dest = tmp_path / "dir"
    dest.mkdir()
    with pytest.raises(ExportError) as info:
        write_jsonl(dest, [{"a": 1}], overwrite=overwrite)
    assert str(info.value) == _EXISTS
    assert sorted(p.name for p in tmp_path.iterdir()) == ["dir"]


@_NO_SYMLINKS
def test_broken_link_counts_as_free_destination(tmp_path):
    dest = tmp_path / "ln.jsonl"
    dest.symlink_to(tmp_path / "gone")
    assert write_jsonl(dest, [{"a": 1}]) == 1
    assert not dest.is_symlink()
    assert dest.read_bytes() == b'{"a":1}\n'


@_NO_SYMLINKS
def test_link_to_a_directory_is_not_overwritable(tmp_path):
    (tmp_path / "d").mkdir()
    dest = tmp_path / "ln"
    dest.symlink_to(tmp_path / "d")
    with pytest.raises(ExportError, match="ya existe"):
        write_jsonl(dest, [], overwrite=True)


@_NO_SYMLINKS
def test_symlink_loop_destination_is_free_like_a_missing_one(tmp_path):
    (tmp_path / "a").symlink_to(tmp_path / "b")
    (tmp_path / "b").symlink_to(tmp_path / "a")
    # path_mode da None: pasa la validación y la escritura atómica reemplaza el enlace.
    assert write_jsonl(tmp_path / "a", [{"a": 1}]) == 1
    assert not (tmp_path / "a").is_symlink()


def test_validation_order_parent_before_destination(tmp_path):
    with pytest.raises(ExportError, match="padre"):
        write_jsonl(tmp_path / "no" / "x", [], overwrite=True)
