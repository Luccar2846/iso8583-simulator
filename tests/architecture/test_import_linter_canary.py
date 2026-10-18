from __future__ import annotations

import subprocess
import sys
from pathlib import Path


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
    return subprocess.run(
        [str(Path(sys.executable).with_name("lint-imports.exe")), "--config", str(config), "--no-cache"],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )


def test_import_linter_detects_direct_and_indirect_violations(tmp_path: Path) -> None:
    direct = _run_canary(tmp_path / "direct", indirect=False)
    indirect = _run_canary(tmp_path / "indirect", indirect=True)

    assert direct.returncode != 0, direct.stdout + direct.stderr
    assert indirect.returncode != 0, indirect.stdout + indirect.stderr
