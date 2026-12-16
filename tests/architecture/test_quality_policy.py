"""Política de calidad de ``02a`` §5.1 mecanizada: configuración, inventario y canarios de cada umbral."""

import ast
import json
import re
import shutil
import subprocess
import sys
import tokenize
import tomllib
from io import StringIO
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

EXPECTED_INVENTORY = {
    "app/cli.py::_run_lote::C901",
    "app/cli.py::_run_lote::PLR0911",
    "features/codec/codec.py::_validate_fields::C901",
    "features/codec/codec.py::decode::C901",
    "features/codec/codec.py::decode::PLR0912",
    "domain/authorizer.py::_first_failure::PLR0911",
    "domain/authorizer.py::Authorizer._decide::C901",
    "domain/authorizer.py::Authorizer._decide::PLR0911",
}

# (archivo, línea completa del ``def``) tal como fija el contrato.
INVENTORY_LINES = {
    "app/cli.py": ["def _run_lote(args: argparse.Namespace) -> int:  # noqa: C901, PLR0911"],
    "features/codec/codec.py": [
        "def _validate_fields(message: Message) -> None:  # noqa: C901",
        "def decode(data: bytes) -> Message:  # noqa: C901, PLR0912",
    ],
    "domain/authorizer.py": [
        "def _first_failure(account: Account) -> str | None:  # noqa: PLR0911",
        "    def _decide(self, fields: dict[int, str]) -> str:  # noqa: C901, PLR0911",
    ],
}

EXPECTED_RUFF = {
    "target-version": "py313",
    "lint": {
        "select": [
            "E4", "E7", "E9", "F", "B", "RUF100", "C901",
            "PLR0911", "PLR0912", "PLR0913", "PLR0915",
        ],
        "per-file-ignores": {
            "tests/**": ["C901", "PLR0911", "PLR0912", "PLR0913", "PLR0915"],
        },
        "mccabe": {"max-complexity": 10},
        "pylint": {
            "max-args": 5,
            "max-branches": 12,
            "max-returns": 6,
            "max-statements": 50,
        },
    },
}  # fmt: skip
EXPECTED_MYPY = {"python_version": "3.13", "files": ["src", "scripts"]}


# --------------------------------------------------------------------------------------
# Detectores (con su autocomprobación)
# --------------------------------------------------------------------------------------


def _qualified_defs(tree: ast.AST) -> dict[int, str]:
    """Línea del ``def`` -> nombre calificado (clases y funciones envolventes)."""
    names: dict[int, str] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                qualified = prefix + child.name
                names[child.lineno] = qualified
                visit(child, qualified + ".")
            elif isinstance(child, ast.ClassDef):
                visit(child, prefix + child.name + ".")
            else:
                visit(child, prefix)

    visit(tree, "")
    return names


_NOQA = re.compile(r"#\s*noqa\b(?P<rest>.*)", re.IGNORECASE)
_CODES = re.compile(r"^\s*:\s*(?P<codes>[A-Z]+[0-9]+(?:\s*,\s*[A-Z]+[0-9]+)*)\s*$")
_OTHER = re.compile(r"#\s*(type:\s*ignore|ruff\s*:|mypy\s*:)", re.IGNORECASE)


def scan_exceptions(source: str, label: str) -> tuple[set[str], list[str]]:
    """Pares ``label::función::regla`` de los ``noqa`` bien puestos y la lista de infracciones."""
    defs = _qualified_defs(ast.parse(source))
    pairs: set[str] = set()
    problems: list[str] = []
    for token in tokenize.generate_tokens(StringIO(source).readline):
        if token.type != tokenize.COMMENT:
            continue
        line = token.start[0]
        text = token.string
        if _OTHER.search(text):
            problems.append(f"{label}:{line}: directiva prohibida {text!r}")
        found = _NOQA.search(text)
        if not found:
            continue
        codes = _CODES.match(found.group("rest"))
        if codes is None:
            problems.append(f"{label}:{line}: noqa sin códigos {text!r}")
        elif line not in defs:
            problems.append(f"{label}:{line}: noqa fuera de la línea de un def {text!r}")
        else:
            for code in re.split(r"\s*,\s*", codes.group("codes")):
                pairs.add(f"{label}::{defs[line]}::{code}")
    return pairs, problems


_ESCAPES = {"cast", "Any"}
_TYPING_MODULES = {"typing", "typing_extensions"}


def scan_type_escapes(source: str) -> list[str]:
    """Usos de ``typing.cast`` y ``typing.Any`` (importados, con alias o por atributo)."""
    tree = ast.parse(source)
    aliases = {"typing", "typing_extensions"}
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in _TYPING_MODULES:
                    aliases.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module in _TYPING_MODULES:
            found.extend(f"from typing import {a.name}" for a in node.names if a.name in _ESCAPES)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr in _ESCAPES
            and isinstance(node.value, ast.Name)
            and node.value.id in aliases
        ):
            found.append(f"{node.value.id}.{node.attr}")
    return found


def _python_files(folder: str) -> list[Path]:
    return sorted((ROOT / folder).rglob("*.py"))


def test_detector_scan_exceptions_sample():
    sample = (
        "class A:\n"
        "    def m(self):  # noqa: C901, PLR0911\n"
        "        def inner():  # noqa: PLR0912\n"
        "            pass\n"
        "async def f():  # noqa: C901\n"
        "    pass\n"
    )
    pairs, problems = scan_exceptions(sample, "x.py")
    assert problems == []
    assert pairs == {
        "x.py::A.m::C901",
        "x.py::A.m::PLR0911",
        "x.py::A.m.inner::PLR0912",
        "x.py::f::C901",
    }


@pytest.mark.parametrize(
    "source",
    [
        "x = 1  # noqa: F401\n",
        "def f():\n    x = 1  # noqa: F841\n    return 1\n",
        "def f():  # noqa\n    pass\n",
        "def f():  # noqa:\n    pass\n",
        "def f():  # NOQA: C901\n    x = 1  # noqa: C901\n",
        "x = 1  # type: ignore\n",
        "x = 1  # type:ignore[attr-defined]\n",
        "# ruff: noqa\n",
        "# mypy: ignore-errors\n",
        "def f():  # noqa: C901 porque sí\n    pass\n",
    ],
)
def test_detector_scan_exceptions_reports_problems(source):
    _, problems = scan_exceptions(source, "x.py")
    assert problems


def test_detector_ignores_marks_inside_strings():
    pairs, problems = scan_exceptions('x = "# noqa: C901 # type: ignore"\n', "x.py")
    assert (pairs, problems) == (set(), [])


@pytest.mark.parametrize(
    "source",
    [
        "from typing import cast\n",
        "from typing import Any\n",
        "from typing import Optional, Any as Cualquiera\n",
        "import typing\nx = typing.cast(int, 1)\n",
        "import typing\ndef f(a: typing.Any): ...\n",
        "import typing as t\nx: t.Any = 1\n",
        "from typing_extensions import Any\n",
    ],
)
def test_detector_type_escapes_positive(source):
    assert scan_type_escapes(source)


def test_detector_type_escapes_negative():
    assert scan_type_escapes("from typing import Optional\nimport typing\nx: typing.Final = 1\n") == []


# --------------------------------------------------------------------------------------
# Configuración e inventario sobre el repositorio
# --------------------------------------------------------------------------------------


def _pyproject():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_ruff_config_is_exact():
    assert _pyproject()["tool"]["ruff"] == EXPECTED_RUFF


def test_mypy_config_is_exact():
    assert _pyproject()["tool"]["mypy"] == EXPECTED_MYPY


def test_dev_extras_and_lock_include_ruff_and_mypy():
    dev = _pyproject()["project"]["optional-dependencies"]["dev"]
    assert "ruff" in dev
    assert "mypy" in dev
    lock = (ROOT / "requirements-dev.lock.txt").read_text(encoding="utf-8").splitlines()
    names = {line.split("==")[0].lower() for line in lock}
    assert {"ruff", "mypy", "mypy_extensions", "librt", "pathspec", "ast_serialize"} <= names
    assert "ruff==0.17.7" in lock
    assert "mypy==2.4.1" in lock


def test_lock_is_sorted_like_pip_freeze():
    text = (ROOT / "requirements-dev.lock.txt").read_text(encoding="utf-8")
    assert text.endswith("\n")
    assert not text.endswith("\n\n")
    lines = text.splitlines()
    assert lines == sorted(lines, key=str.lower)
    assert all("==" in line for line in lines)


def test_inventory_in_src_is_exactly_the_contract():
    pairs: set[str] = set()
    problems: list[str] = []
    for path in _python_files("src"):
        label = path.relative_to(ROOT / "src" / "iso8583sim").as_posix()
        found, bad = scan_exceptions(path.read_text(encoding="utf-8"), label)
        pairs |= found
        problems += bad
    assert problems == []
    assert pairs == EXPECTED_INVENTORY


def test_inventory_lines_are_literal():
    for relative, lines in INVENTORY_LINES.items():
        text = (ROOT / "src" / "iso8583sim" / relative).read_text(encoding="utf-8").splitlines()
        for line in lines:
            assert text.count(line) == 1, line


def test_scripts_have_no_exceptions():
    for path in _python_files("scripts"):
        pairs, problems = scan_exceptions(path.read_text(encoding="utf-8"), path.name)
        assert pairs == set()
        assert problems == []


def test_no_type_escapes_in_src_and_scripts():
    for path in _python_files("src") + _python_files("scripts"):
        assert scan_type_escapes(path.read_text(encoding="utf-8")) == [], str(path)


# --------------------------------------------------------------------------------------
# Canarios sobre una copia desechable
# --------------------------------------------------------------------------------------


@pytest.fixture
def work(tmp_path):
    """Copia de ``src``, ``tests``, ``scripts`` y ``pyproject.toml``; REPO no se toca."""
    target = tmp_path / "copy"
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".*_cache", "*.egg-info")
    for name in ("src", "tests", "scripts"):
        shutil.copytree(ROOT / name, target / name, ignore=ignore)
    shutil.copy2(ROOT / "pyproject.toml", target / "pyproject.toml")
    return target


def _ruff(work):
    """Hallazgos de ``ruff`` en la copia: lista de ``(ruta, línea, regla)``."""
    done = subprocess.run(
        [sys.executable, "-m", "ruff", "check", ".", "--no-cache", "--output-format", "json"],
        cwd=work,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode in (0, 1), done.stdout + done.stderr
    items = json.loads(done.stdout)
    assert (done.returncode == 0) == (items == [])
    return [
        (Path(item["filename"]).relative_to(work).as_posix(), item["location"]["row"], item["code"])
        for item in items
    ]


def _codes(work):
    return sorted(code for _, _, code in _ruff(work))


def _mypy(work):
    return subprocess.run(
        [sys.executable, "-m", "mypy", "--cache-dir", str(work / ".mc")],
        cwd=work,
        capture_output=True,
        text=True,
        check=False,
    )


def _write(work, relative, text):
    path = work / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_control_copy_passes_ruff_and_mypy(work):
    assert _ruff(work) == []
    done = _mypy(work)
    assert done.returncode == 0, done.stdout + done.stderr


def _ifs(count):
    body = "".join(f"    if a == {i}:\n        a += 1\n" for i in range(count))
    return f"def canary(a):\n{body}    return a\n"


def _pairs(count):
    body = "".join(f"    if a == {i}:\n        a += 1\n    else:\n        a += 2\n" for i in range(count))
    return body


def _returns(count):
    body = "".join(f"    if a == {i}:\n        return {i}\n" for i in range(count))
    return f"def canary(a):\n{body}    return a\n"


def _args(count):
    names = ", ".join("abcdefgh"[:count])
    return f"def canary({names}):\n    return a\n"


def _statements(count):
    body = "".join(f"    x = {i}\n" for i in range(count))
    return f"def canary():\n{body}    return x\n"


def _branches_ok():
    return "def canary(a):\n" + _pairs(6) + "    return a\n"


def _branches_over():
    return "def canary(a):\n" + _pairs(6) + "    if a == 99:\n        a += 1\n    return a\n"


CANARIES = [
    ("C901", _ifs(9), _ifs(10)),
    ("PLR0912", _branches_ok(), _branches_over()),
    ("PLR0911", _returns(5), _returns(6)),
    ("PLR0913", _args(5), _args(6)),
    ("PLR0915", _statements(50), _statements(51)),
]


@pytest.mark.parametrize(("rule", "at_limit", "over_limit"), CANARIES, ids=[c[0] for c in CANARIES])
@pytest.mark.parametrize("folder", ["src/iso8583sim", "scripts"])
def test_threshold_both_sides(work, rule, at_limit, over_limit, folder):
    target = f"{folder}/canary_threshold.py"
    _write(work, target, at_limit)
    assert _ruff(work) == [], rule
    _write(work, target, over_limit)
    assert _ruff(work) == [(target, 1, rule)]


def test_canaries_do_not_trip_other_rules_when_far_over(work):
    # el límite de cada regla es independiente: sin C901 ni PLR0912 en el canario de PLR0912
    _write(work, "src/iso8583sim/canary_threshold.py", _branches_over())
    assert _codes(work) == ["PLR0912"]


def test_tests_are_exempt_only_from_complexity(work):
    body = _ifs(12).replace("def canary(a):", "def canary(a, b, c, d, e, f):")
    _write(work, "tests/sub/test_canary.py", body)
    assert _ruff(work) == []
    _write(work, "tests/sub/test_canary.py", "import os\n" + body)
    assert _ruff(work) == [("tests/sub/test_canary.py", 1, "F401")]


@pytest.mark.parametrize(
    ("relative", "line", "rules"),
    [
        ("app/cli.py", INVENTORY_LINES["app/cli.py"][0], ["C901", "PLR0911"]),
        ("features/codec/codec.py", INVENTORY_LINES["features/codec/codec.py"][0], ["C901"]),
        ("features/codec/codec.py", INVENTORY_LINES["features/codec/codec.py"][1], ["C901", "PLR0912"]),
        ("domain/authorizer.py", INVENTORY_LINES["domain/authorizer.py"][0], ["PLR0911"]),
        ("domain/authorizer.py", INVENTORY_LINES["domain/authorizer.py"][1], ["C901", "PLR0911"]),
    ],
)
def test_removing_each_noqa_fails_with_exactly_its_rules(work, relative, line, rules):
    path = work / "src" / "iso8583sim" / relative
    lines = path.read_text(encoding="utf-8").splitlines()
    index = lines.index(line)
    lines[index] = line.split("  # noqa")[0]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    found = _ruff(work)
    rel = f"src/iso8583sim/{relative}"
    assert sorted(found) == sorted((rel, index + 1, rule) for rule in rules)


def test_unneeded_noqa_is_ruf100(work):
    _write(work, "src/iso8583sim/canary_noqa.py", "def canary(a):  # noqa: PLR0911\n    return a\n")
    assert [code for _, _, code in _ruff(work)] == ["RUF100"]


def test_unneeded_noqa_in_tests_is_ruf100(work):
    _write(work, "tests/test_canary_noqa.py", "x = 1  # noqa: F401\n")
    assert [code for _, _, code in _ruff(work)] == ["RUF100"]


@pytest.mark.parametrize("folder", ["src/iso8583sim", "scripts"])
def test_mypy_fails_on_injected_type_error(work, folder):
    _write(work, f"{folder}/canary_types.py", "value: int = 'texto'\n")
    done = _mypy(work)
    assert done.returncode != 0
    assert "canary_types.py" in done.stdout
