"""Destinos vistos desde ``iso8583sim lote`` cuando ``Path.stat`` falla (spec 032).

El fallo se simula sustituyendo ``Path.stat`` para una sola ruta: así un permiso denegado no se
confunde con «no existe», como pasaría en Python 3.14 con ``exists``/``is_dir``.
"""

import errno
import os
import sys
from pathlib import Path

import pytest

from iso8583sim.app import cli

BASE = ["lote", "--semilla", "1", "--cantidad", "5", "--inicio", "2026-03-01"]
_REAL_STAT = Path.stat
_NO_SYMLINKS = pytest.mark.skipif(sys.platform == "win32", reason="enlaces simbólicos en Windows")


def _fail_stat_for(monkeypatch, target: Path, code: int) -> None:
    def fake(self, *args, **kwargs):
        if self == target:
            raise OSError(code, os.strerror(code), str(self))
        return _REAL_STAT(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", fake)


def _run(argv, capsys):
    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.mark.parametrize("code", [errno.EACCES, errno.ENAMETOOLONG, errno.EIO])
def test_unusable_destination(tmp_path, monkeypatch, capsys, code):
    dest = tmp_path / "out.jsonl"
    _fail_stat_for(monkeypatch, dest, code)
    status, out, err = _run([*BASE, "--salida", str(dest)], capsys)
    assert status == 3
    assert out == ""
    assert err.startswith(f"error: el destino no es utilizable: {str(dest)!r}: ")
    assert err.count("\n") == 1
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("code", [errno.EACCES, errno.ENAMETOOLONG])
def test_unusable_parent(tmp_path, monkeypatch, capsys, code):
    sub = tmp_path / "sub"
    sub.mkdir()
    dest = sub / "out.jsonl"
    _fail_stat_for(monkeypatch, sub, code)
    status, out, err = _run([*BASE, "--salida", str(dest)], capsys)
    assert status == 3
    assert out == ""
    assert err.startswith(f"error: el destino no es utilizable: {str(dest)!r}: ")
    assert "no existe" not in err
    assert list(sub.iterdir()) == []


def test_unusable_reversal_destination(tmp_path, monkeypatch, capsys):
    reversals = tmp_path / "rev.jsonl"
    _fail_stat_for(monkeypatch, reversals, errno.EACCES)
    argv = [*BASE, "--salida", str(tmp_path / "l.jsonl"), "--reversos-por-mil", "100"]
    status, out, err = _run([*argv, "--reversos-salida", str(reversals)], capsys)
    assert status == 3
    assert out == ""
    assert "no es utilizable" in err
    assert list(tmp_path.iterdir()) == []


def test_missing_parent(tmp_path, capsys):
    dest = tmp_path / "no" / "out.jsonl"
    status, out, err = _run([*BASE, "--salida", str(dest)], capsys)
    assert (status, out) == (3, "")
    assert err == f"error: el directorio padre no existe: {dest}\n"


def test_parent_is_a_file(tmp_path, capsys):
    file = tmp_path / "f"
    file.write_text("x")
    dest = file / "out.jsonl"
    status, _, err = _run([*BASE, "--salida", str(dest)], capsys)
    assert status == 3
    assert err == f"error: el directorio padre no existe: {dest}\n"


def test_existing_file_without_overwrite(tmp_path, capsys):
    dest = tmp_path / "out.jsonl"
    dest.write_text("viejo")
    status, _, err = _run([*BASE, "--salida", str(dest)], capsys)
    assert status == 3
    assert err == f"error: el destino ya existe y no se puede sobrescribir: {dest}\n"
    assert dest.read_text() == "viejo"


def test_existing_file_with_overwrite_is_written(tmp_path, capsys):
    dest = tmp_path / "out.jsonl"
    dest.write_text("viejo")
    status, out, _ = _run([*BASE, "--salida", str(dest), "--sobrescribir"], capsys)
    assert status == 0
    assert out == f"lote: 5 -> {dest}\n"
    assert dest.read_text() != "viejo"


def test_directory_is_not_overwritten_even_with_overwrite(tmp_path, capsys):
    dest = tmp_path / "dir"
    dest.mkdir()
    status, _, err = _run([*BASE, "--salida", str(dest), "--sobrescribir"], capsys)
    assert status == 3
    assert err == f"error: el destino ya existe y no se puede sobrescribir: {dest}\n"


@_NO_SYMLINKS
def test_broken_link_is_a_free_destination(tmp_path, capsys):
    dest = tmp_path / "ln.jsonl"
    dest.symlink_to(tmp_path / "gone")
    status, out, _ = _run([*BASE, "--salida", str(dest)], capsys)
    assert status == 0
    assert out == f"lote: 5 -> {dest}\n"


@_NO_SYMLINKS
def test_link_loop_is_a_free_destination_for_the_check(tmp_path):
    (tmp_path / "a").symlink_to(tmp_path / "b")
    (tmp_path / "b").symlink_to(tmp_path / "a")
    assert cli._destination_error(str(tmp_path / "a"), False) is None


def test_destination_error_direct(tmp_path, monkeypatch):
    dest = tmp_path / "x"
    _fail_stat_for(monkeypatch, dest, errno.EACCES)
    message = cli._destination_error(str(dest), False)
    assert message is not None
    assert message.startswith(f"el destino no es utilizable: {str(dest)!r}: ")
