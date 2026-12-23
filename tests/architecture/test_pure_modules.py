"""Módulos sin E/S: solo importan lo permitido, sin funciones de E/S, azar global ni reloj (spec 028).

Recorre ``domain/``, ``features/codec/``, ``features/generation/`` y ``usecases/``. Los casos de uso
que exportan (``export*``) pueden además importar ``pathlib`` y ``features.export``, en quien delegan
la escritura (spec 031). El detector recibe código fuente y se prueba aparte con una muestra por forma de rechazo.
El recorrido mira nombres escritos en el código: no detecta rodeos deliberados.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[2] / "src" / "iso8583sim"

ALLOWED_EXTERNAL = {
    "__future__",
    "dataclasses",
    "datetime",
    "enum",
    "itertools",
    "math",
    "random",
    "typing",
}
FORBIDDEN_NAMES = {"open", "print", "input", "breakpoint", "exec", "eval", "compile", "__import__"}
CLOCK_ATTRIBUTES = {"now", "utcnow", "today"}
FILE_ATTRIBUTES = {
    "open",
    "read_text",
    "read_bytes",
    "write_text",
    "write_bytes",
    "mkdir",
    "touch",
    "unlink",
    "rename",
}
EXPORT_MODULE = "iso8583sim.features.export"


def _is_export(dotted: str) -> bool:
    return dotted == EXPORT_MODULE or dotted.startswith(EXPORT_MODULE + ".")


def _import_violations(node: ast.Import | ast.ImportFrom, exports: bool) -> list[str]:
    allowed = ALLOWED_EXTERNAL | {"pathlib"} if exports else ALLOWED_EXTERNAL
    found: list[str] = []
    if isinstance(node, ast.Import):
        for alias in node.names:
            root = alias.name.split(".")[0]
            if _is_export(alias.name) and not exports:
                found.append(f"import de export: {alias.name}")
            elif root == "random" and alias.asname is not None:
                found.append(f"alias de random: {alias.asname}")
            elif root != "iso8583sim" and root not in allowed:
                found.append(f"import no permitido: {alias.name}")
        return found
    module = node.module or ""
    if node.level > 1:
        return [f"import relativo de {node.level} puntos: {module}"]
    if node.level == 1:
        return []
    root = module.split(".")[0]
    if _is_export(module) or any(_is_export(f"{module}.{alias.name}") for alias in node.names):
        if not exports:
            found.append(f"import de export: {module}")
    elif root == "random":
        found.extend(
            f"azar global: from random import {alias.name}"
            for alias in node.names
            if alias.name != "Random" or alias.asname is not None
        )
    elif root != "iso8583sim" and root not in allowed:
        found.append(f"import no permitido: {module}")
    return found


def _is_random_call(node: ast.Call) -> bool:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id == "Random"
    return isinstance(func, ast.Attribute) and func.attr == "Random"


def _violations(source: str, exports: bool = False) -> list[str]:
    """Devuelve una descripción por cada incumplimiento del contrato en ``source``.

    ``exports`` dice si el archivo es un caso de uso que exporta.
    """
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            found.extend(_import_violations(node, exports))
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            found.append(f"nombre prohibido: {node.id}")
        elif isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == "random" and node.attr != "Random":
                found.append(f"azar global: random.{node.attr}")
            if node.attr in CLOCK_ATTRIBUTES:
                found.append(f"lectura del reloj: {node.attr}")
            if node.attr in FILE_ATTRIBUTES:
                found.append(f"acceso a archivos: {node.attr}")
        elif isinstance(node, ast.Call) and _is_random_call(node) and not node.args and not node.keywords:
            found.append("Random sin semilla")
    return found


def _watched_files() -> list[Path]:
    return [
        path
        for relative in ("domain", "features/codec", "features/generation", "usecases")
        for path in sorted((PACKAGE / relative).rglob("*.py"))
    ]


def _exports(path: Path) -> bool:
    relative = path.relative_to(PACKAGE)
    return relative.parts[0] == "usecases" and path.name.startswith("export")


def test_watched_files_are_found() -> None:
    names = {path.relative_to(PACKAGE).as_posix() for path in _watched_files()}
    assert "domain/reversals.py" in names
    assert "features/codec/codec.py" in names
    assert "features/generation/transactions.py" in names
    assert "usecases/batch_authorization.py" in names
    assert "usecases/reversals.py" in names
    assert {"usecases/export.py", "usecases/export_reversals.py"} <= names
    assert sorted(p.name for p in _watched_files() if _exports(p)) == ["export.py", "export_reversals.py"]
    assert not any(name.startswith("features/export") for name in names)
    assert len(names) >= 15


@pytest.mark.parametrize("path", _watched_files(), ids=lambda p: p.relative_to(PACKAGE).as_posix())
def test_module_has_no_io_global_random_or_clock(path: Path) -> None:
    assert _violations(path.read_text(encoding="utf-8"), _exports(path)) == []


@pytest.mark.parametrize(
    "source",
    [
        "import os",
        "import os.path",
        "import subprocess\n",
        "from shutil import copy",
        "from sqlite3 import connect",
        "import pathlib as p",
        "def f():\n    import socket\n",
        "def f():\n    from os import getcwd\n",
        "import iso8583sim.features.export",
        "import iso8583sim.features.export.jsonl",
        "from iso8583sim.features.export import write_jsonl",
        "from iso8583sim.features.export.jsonl import write_jsonl",
        "from iso8583sim.features import export",
        "from ..codec import encode",
        "from ... import x",
        "x = open('a')",
        "f = open",
        "def g():\n    print('x')",
        "input()",
        "breakpoint()",
        "exec('1')",
        "eval('1')",
        "compile('1', 'a', 'exec')",
        "__import__('os')",
        "import random\nx = random.random()",
        "import random\nx = random.SystemRandom()",
        "import random\nx = random.randint(1, 2)",
        "from random import randint",
        "from random import Random, choice",
        "import random\nr = random.Random()",
        "from random import Random\nr = Random()",
        "from datetime import datetime\nx = datetime.now()",
        "from datetime import datetime\nx = datetime.utcnow()",
        "from datetime import date\nx = date.today()",
        "import datetime\nx = datetime.datetime.now()",
        "import random as azar",
        "from random import Random as R",
        "def f(path):\n    return path.read_text()",
        "def f(path):\n    return path.open()",
    ],
)
def test_detector_flags_each_form(source: str) -> None:
    assert _violations(source) != []


@pytest.mark.parametrize(
    "source",
    [
        "import os",
        "import shutil",
        "def f():\n    import os\n",
        "x = open('a')",
        "from pathlib import Path\ndef f(p):\n    Path(p).write_text('x')",
        "from pathlib import Path\ndef f(p):\n    with Path(p).open() as h:\n        return h",
        "import random as azar",
        "from datetime import datetime\nx = datetime.now()",
    ],
)
def test_detector_flags_each_form_in_export_modules(source: str) -> None:
    assert _violations(source, exports=True) != []


@pytest.mark.parametrize(
    "source",
    [
        "from pathlib import Path",
        "from iso8583sim.features.export import ExportError, write_jsonl",
        "from iso8583sim.features import export",
        "import iso8583sim.features.export",
    ],
)
def test_export_modules_may_use_paths_and_the_export_feature(source: str) -> None:
    assert _violations(source, exports=True) == []
    assert _violations(source) != []


@pytest.mark.parametrize(
    "source",
    [
        "import random\nr = random.Random(1)",
        "import random\nr = random.Random(seed=1)",
        "from random import Random\nr = Random(f'spend:{3}')",
        "from .codec import encode",
        "from . import codec",
        "import math",
        "import itertools, dataclasses, enum, typing",
        "from __future__ import annotations",
        "from datetime import datetime, timedelta\nx = datetime(2026, 1, 1) + timedelta(days=1)",
        "from iso8583sim.domain.batch import BatchRecord",
        "from iso8583sim.features.codec import encode",
        "import iso8583sim.shared.errors",
        "def reopen():\n    return 'open'",
    ],
)
def test_detector_allows_permitted_uses(source: str) -> None:
    assert _violations(source) == []


def test_detector_reports_the_right_kind() -> None:
    assert _violations("import os") == ["import no permitido: os"]
    assert _violations("import random\nrandom.random()") == ["azar global: random.random"]
    assert _violations("x.now()") == ["lectura del reloj: now"]
    assert _violations("from random import Random\nRandom()") == ["Random sin semilla"]
    assert _violations("import random as azar") == ["alias de random: azar"]
    assert _violations("p.write_text('x')") == ["acceso a archivos: write_text"]
