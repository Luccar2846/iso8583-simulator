from __future__ import annotations

import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest


def _find_lint_imports(dirs: tuple[Path, ...] | list[Path]) -> Path:
    executable_suffix = sysconfig.get_config_var("EXE") or ""
    executable_name = f"lint-imports{executable_suffix}"
    searched = tuple(Path(directory) for directory in dirs)
    for directory in searched:
        candidate = directory / executable_name
        if candidate.is_file():
            return candidate
    locations = ", ".join(str(directory) for directory in searched)
    raise AssertionError(f"No se encontró {executable_name}; directorios buscados: {locations}")


def _run_canary(tmp_path: Path, *, indirect: bool) -> subprocess.CompletedProcess[str]:
    package = tmp_path / "canary_pkg"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "a.py").write_text(
        "from canary_pkg.mid import relay\n" if indirect else "from canary_pkg.b import value\n",
        encoding="utf-8",
    )
    (package / "b.py").write_text("value = 1\n", encoding="utf-8")
    if indirect:
        (package / "mid.py").write_text("from canary_pkg.b import value as relay\n", encoding="utf-8")

    config = tmp_path / "pyproject.toml"
    config.write_text(
        "[tool.importlinter]\n"
        'root_package = "canary_pkg"\n\n'
        "[[tool.importlinter.contracts]]\n"
        'name = "Canary feature independence"\n'
        'type = "independence"\n'
        'modules = ["canary_pkg.a", "canary_pkg.b"]\n',
        encoding="utf-8",
    )
    executable_dirs = (Path(sys.executable).parent, Path(sysconfig.get_path("scripts")))
    executable = _find_lint_imports(executable_dirs)
    return subprocess.run(
        [str(executable), "--config", str(config), "--no-cache"],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )


def test_import_linter_detects_direct_and_indirect_violations(tmp_path: Path) -> None:
    direct = _run_canary(tmp_path / "direct", indirect=False)
    indirect = _run_canary(tmp_path / "indirect", indirect=True)

    assert direct.returncode != 0, direct.stdout + direct.stderr
    assert "Canary feature independence BROKEN" in direct.stdout + direct.stderr
    assert indirect.returncode != 0, indirect.stdout + indirect.stderr
    assert "Canary feature independence BROKEN" in indirect.stdout + indirect.stderr


def test_find_lint_imports_reports_searched_directory(tmp_path: Path) -> None:
    with pytest.raises(AssertionError) as excinfo:
        _find_lint_imports([tmp_path])

    assert str(tmp_path) in str(excinfo.value)


def test_find_lint_imports_uses_interpreter_suffix(tmp_path: Path) -> None:
    suffix = sysconfig.get_config_var("EXE") or ""
    executable = tmp_path / f"lint-imports{suffix}"
    executable.write_text("", encoding="utf-8")

    assert _find_lint_imports([tmp_path]) == executable
