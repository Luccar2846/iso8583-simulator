"""Comando único ``scripts/verificar.py``: orden, parada en el primer fallo y código de salida."""

import importlib.util
import inspect
import os
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "verificar.py"
NAMES = ["ruff", "mypy", "lint-imports", "pytest"]


def _load():
    spec = importlib.util.spec_from_file_location("verificar_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def verificar():
    return _load()


def test_commands_exact_with_fallback_path(verificar, tmp_path):
    python = str(tmp_path / "bin" / "python")
    expected_lint = str(tmp_path / "bin" / "lint-imports")
    assert verificar.commands(python) == [
        ("ruff", [python, "-m", "ruff", "check", "."]),
        ("mypy", [python, "-m", "mypy"]),
        ("lint-imports", [expected_lint]),
        ("pytest", [python, "-m", "pytest"]),
    ]


def test_commands_find_lint_imports_next_to_python(verificar, tmp_path):
    folder = tmp_path / "bin"
    folder.mkdir()
    tool = folder / "lint-imports"
    tool.write_text("#!/bin/sh\n", encoding="utf-8")
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    steps = dict(verificar.commands(str(folder / "python")))
    assert steps["lint-imports"] == [shutil_which(folder)]


def shutil_which(folder):
    import shutil

    found = shutil.which("lint-imports", path=str(folder))
    assert found is not None
    return found


def test_commands_for_the_suite_interpreter(verificar):
    steps = verificar.commands(sys.executable)
    assert [name for name, _ in steps] == NAMES
    assert steps[3][1] == [sys.executable, "-m", "pytest"]
    lint = Path(steps[2][1][0])
    assert lint.parent == Path(sys.executable).parent
    assert lint.name.startswith("lint-imports")


def test_default_python_is_sys_executable(verificar):
    assert inspect.signature(verificar.main).parameters["python"].default == sys.executable


def test_all_green(verificar, capsys):
    calls = []

    def run(command):
        calls.append(command)
        return 0

    assert verificar.main(run, "py") == 0
    assert calls == [command for _, command in verificar.commands("py")]
    out = capsys.readouterr().out.splitlines()
    assert out == ["== ruff", "== mypy", "== lint-imports", "== pytest", "OK"]


@pytest.mark.parametrize("code", [1, 2, 127, -9, -1, 255])
@pytest.mark.parametrize("failing", range(4))
def test_stops_at_first_failure(verificar, capsys, failing, code):
    commands = [command for _, command in verificar.commands("py")]
    calls = []

    def run(command):
        calls.append(command)
        return code if len(calls) == failing + 1 else 0

    assert verificar.main(run, "py") == 1
    assert calls == commands[: failing + 1]
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == f"FALLA: {NAMES[failing]}"
    assert out == [f"== {name}" for name in NAMES[: failing + 1]] + [out[-1]]
    assert "OK" not in out


def test_later_failures_do_not_matter_after_the_first(verificar):
    seen = []

    def run(command):
        seen.append(command)
        return 5

    assert verificar.main(run, "py") == 1
    assert len(seen) == 1


def test_real_runner_returns_exit_code_and_127_when_missing(verificar, capfd):
    run = inspect.signature(verificar.main).parameters["run"].default
    assert run([sys.executable, "-c", "raise SystemExit(0)"]) == 0
    assert run([sys.executable, "-c", "raise SystemExit(3)"]) == 3
    assert run([str(ROOT / "no-existe" / "herramienta")]) == 127
    run([sys.executable, "-c", "import sys; print('salida'); print('error', file=sys.stderr)"])
    captured = capfd.readouterr()
    assert "salida" in captured.out
    assert "error" in captured.err


def test_missing_executable_counts_as_failed_step(verificar, capsys, tmp_path):
    python = str(tmp_path / "no-existe" / "python")
    assert verificar.main(python=python) == 1
    out = capsys.readouterr().out.splitlines()
    assert out == ["== ruff", "FALLA: ruff"]


def test_script_has_main_guard():
    text = SCRIPT.read_text(encoding="utf-8")
    assert 'if __name__ == "__main__":\n    raise SystemExit(main())\n' in text
    assert os.sep  # el script no cambia de directorio
    assert "chdir" not in text
