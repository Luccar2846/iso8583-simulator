"""Consultas de rutas (02a §2.3, spec 032): ``src/`` no usa las que esconden errores en 3.14.

Recorre todo ``src/`` con ``ast`` y falla si aparece un nombre prohibido, como atributo, como
nombre suelto o importado con ``from``. Mira nombres escritos: no detecta rodeos con ``getattr``.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"

FORBIDDEN = frozenset(
    {
        "exists",
        "lexists",
        "is_dir",
        "is_file",
        "is_symlink",
        "is_mount",
        "is_junction",
        "is_block_device",
        "is_char_device",
        "is_fifo",
        "is_socket",
        "isdir",
        "isfile",
        "islink",
        "ismount",
    }
)


def _violations(source: str) -> list[str]:
    """Nombres prohibidos que aparecen en ``source`` (atributo, nombre o import ``from``)."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN:
            found.append(node.attr)
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN:
            found.append(node.id)
        elif isinstance(node, ast.ImportFrom):
            found.extend(alias.name for alias in node.names if alias.name in FORBIDDEN)
    return found


def test_src_was_located():
    files = sorted(SRC.rglob("*.py"))
    assert len(files) > 20
    assert SRC / "iso8583sim" / "features" / "export" / "jsonl.py" in files


def test_src_has_no_forbidden_path_queries():
    offenders = {}
    for file in sorted(SRC.rglob("*.py")):
        found = _violations(file.read_text(encoding="utf-8"))
        if found:
            offenders[str(file.relative_to(SRC))] = found
    assert offenders == {}


# --- el detector ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(FORBIDDEN))
def test_detects_every_name_as_attribute(name):
    assert _violations(f"p.{name}()") == [name]
    assert _violations(f"os.path.{name}(x)") == [name]


@pytest.mark.parametrize("name", sorted(FORBIDDEN))
def test_detects_every_name_imported_or_bare(name):
    assert _violations(f"from os.path import {name}") == [name]
    assert _violations(f"from os.path import {name} as q") == [name]
    assert _violations(f"{name}(x)") == [name]


def test_detects_inside_nested_code():
    source = "class A:\n    def f(self):\n        return [p for p in q if p.exists()]\n"
    assert _violations(source) == ["exists"]


def test_does_not_flag_allowed_code():
    source = (
        "import os, stat\n"
        "from pathlib import Path\n"
        "mode = Path('x').stat().st_mode\n"
        "stat.S_ISDIR(mode)\n"
        "os.path.join('a', 'b')\n"
        "existence = 1\n"
        "p.exists_not()\n"
    )
    assert _violations(source) == []


def test_locates_src_from_this_file_not_from_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert (SRC / "iso8583sim").is_dir()
