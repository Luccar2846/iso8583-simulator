"""Comando único de verificación: ruff, mypy, lint-imports y pytest, en ese orden."""

import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path


def commands(python: str) -> list[tuple[str, list[str]]]:
    """Los cuatro pasos, en orden, como ``(nombre, comando)``."""
    folder = Path(python).parent
    lint_imports = shutil.which("lint-imports", path=str(folder)) or str(folder / "lint-imports")
    return [
        ("ruff", [python, "-m", "ruff", "check", "."]),
        ("mypy", [python, "-m", "mypy"]),
        ("lint-imports", [lint_imports]),
        ("pytest", [python, "-m", "pytest"]),
    ]


def _run_real(command: list[str]) -> int:
    """Corre el comando heredando stdout y stderr; 127 si el ejecutable no existe."""
    try:
        return subprocess.run(command, check=False).returncode
    except FileNotFoundError:
        return 127


def main(run: Callable[[list[str]], int] = _run_real, python: str = sys.executable) -> int:
    """Corre los pasos hasta el primero que falla; devuelve 0 solo si pasan los cuatro."""
    for name, command in commands(python):
        print(f"== {name}", flush=True)
        if run(command) != 0:
            print(f"FALLA: {name}", flush=True)
            return 1
    print("OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
