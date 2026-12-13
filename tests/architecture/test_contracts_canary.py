"""Canarios de los seis contratos de import-linter del proyecto.

Cada caso copia ``src`` y ``pyproject.toml`` a ``tmp_path``, agrega un import prohibido a la
copia y comprueba que ``lint-imports`` rompe exactamente el contrato esperado. Nunca se
escribe en el árbol real.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

CAPAS = "Capas del paquete"
FEATURES = "Features independientes"
USECASES = "Casos de uso por capas"
AUTORIZADOR = "Autorizador solo depende del codec"
REVERSOS = "Reversos no dependen de ninguna exportacion"
LOTE = "Autorizacion del lote no depende de ninguna exportacion"
TODOS = (CAPAS, FEATURES, USECASES, AUTORIZADOR, REVERSOS, LOTE)

# (relación, módulo de origen, módulo destino importado, contrato que debe romperse).
# Los pares se eligieron porque rompen un solo contrato (los imports son transitivos), salvo
# ``authorizer->export``, que alcanza ``batch_authorization`` y rompe dos:
# ``shared`` → ``usecases`` usa un módulo nuevo de la copia que nadie importa, porque
# cualquier módulo existente de ``shared`` es alcanzable desde las features y rompería
# también ``Features independientes``.
CASOS = [
    ("shared->usecases", "shared/canario.py", "iso8583sim.usecases.authorizer", CAPAS),
    ("features->app", "features/export/jsonl.py", "iso8583sim.app.main", CAPAS),
    ("usecases->app", "usecases/authorizer.py", "iso8583sim.app.main", CAPAS),
    ("export->generation", "features/export/jsonl.py", "iso8583sim.features.generation", FEATURES),
    ("export->codec", "features/export/jsonl.py", "iso8583sim.features.codec", FEATURES),
    ("batch->reversals", "usecases/batch.py", "iso8583sim.usecases.reversals", USECASES),
    ("batch->authorizer", "usecases/batch.py", "iso8583sim.usecases.authorizer", USECASES),
    (
        "export_reversals->export",
        "usecases/export_reversals.py",
        "iso8583sim.usecases.export",
        USECASES,
    ),
    (
        "authorizer->generation",
        "usecases/authorizer.py",
        "iso8583sim.features.generation",
        AUTORIZADOR,
    ),
    (
        "authorizer->export",
        "usecases/authorizer.py",
        "iso8583sim.features.export",
        (AUTORIZADOR, LOTE),
    ),
    ("reversals->export", "usecases/reversals.py", "iso8583sim.features.export", (REVERSOS,)),
    (
        "batch_authorization->export",
        "usecases/batch_authorization.py",
        "iso8583sim.features.export",
        (LOTE,),
    ),
    (
        "batch->batch_authorization",
        "usecases/batch.py",
        "iso8583sim.usecases.batch_authorization",
        (USECASES,),
    ),
    (
        "reversals->batch_authorization",
        "usecases/reversals.py",
        "iso8583sim.usecases.batch_authorization",
        (USECASES,),
    ),
    (
        "batch_authorization->reversals",
        "usecases/batch_authorization.py",
        "iso8583sim.usecases.reversals",
        (USECASES,),
    ),
]


def _lint_imports() -> Path:
    name = "lint-imports" + (sysconfig.get_config_var("EXE") or "")
    for directory in (Path(sys.executable).parent, Path(sysconfig.get_path("scripts"))):
        candidate = directory / name
        if candidate.is_file():
            return candidate
    raise AssertionError(f"No se encontró {name} junto a {sys.executable}")


def _copy_project(tmp_path: Path) -> Path:
    copy = tmp_path / "copia"
    copy.mkdir()
    shutil.copytree(
        ROOT / "src",
        copy / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info"),
    )
    shutil.copy2(ROOT / "pyproject.toml", copy / "pyproject.toml")
    return copy


def _run(copy: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(copy / "src")
    return subprocess.run(
        [str(_lint_imports()), "--config", str(copy / "pyproject.toml"), "--no-cache"],
        cwd=copy,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def _estados(output: str) -> dict[str, str]:
    return {
        match.group(1): match.group(2)
        for match in re.finditer(r"^(.+?) (KEPT|BROKEN)$", output, re.MULTILINE)
    }


def test_control_copia_sin_cambios_cumple_los_seis_contratos(tmp_path: Path) -> None:
    result = _run(_copy_project(tmp_path))
    output = result.stdout + result.stderr

    assert result.returncode == 0, output
    assert "Contracts: 6 kept, 0 broken." in output
    assert _estados(output) == {name: "KEPT" for name in TODOS}


@pytest.mark.parametrize(
    ("relation", "origin", "target", "contract"),
    CASOS,
    ids=[caso[0] for caso in CASOS],
)
def test_import_prohibido_rompe_exactamente_su_contrato(
    tmp_path: Path, relation: str, origin: str, target: str, contract: str | tuple[str, ...]
) -> None:
    copy = _copy_project(tmp_path)
    module = copy / "src" / "iso8583sim" / origin
    existing = module.read_text(encoding="utf-8") if module.exists() else ""
    module.write_text(existing + f"\nimport {target}  # noqa: F401\n", encoding="utf-8")

    result = _run(copy)
    output = result.stdout + result.stderr

    expected = (contract,) if isinstance(contract, str) else contract
    broken = len(expected)
    assert result.returncode != 0, f"{relation}: {output}"
    assert f"Contracts: {6 - broken} kept, {broken} broken." in output, f"{relation}: {output}"
    estados = _estados(output)
    assert sorted(name for name, state in estados.items() if state == "BROKEN") == sorted(expected)
    assert len(estados) == 6
