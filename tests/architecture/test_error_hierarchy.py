"""Jerarquía de errores: raíz común ``Iso8583SimError`` y bases exactas de cada error propio."""

from __future__ import annotations

import importlib
import importlib.util
import inspect
import pkgutil
from pathlib import Path

import pytest

import iso8583sim
from iso8583sim.app.cli import _LoteExit
from iso8583sim.features.codec import CodecError
from iso8583sim.features.export import ExportError
from iso8583sim.features.generation import InvalidParameterError
from iso8583sim.shared import Iso8583SimError
from iso8583sim.domain.authorizer import InvalidAccountError, InvalidRequestError
from iso8583sim.domain.recharge_messages import RechargeRequestError
from iso8583sim.usecases.batch import BatchError

# (clase, módulo donde se define, bases exactas en orden)
EXPECTED_BASES = {
    "CodecError": (CodecError, "iso8583sim.features.codec.errors", (Iso8583SimError, ValueError)),
    "InvalidParameterError": (
        InvalidParameterError,
        "iso8583sim.features.generation.errors",
        (Iso8583SimError, ValueError),
    ),
    "ExportError": (ExportError, "iso8583sim.features.export.jsonl", (Iso8583SimError,)),
    "BatchError": (BatchError, "iso8583sim.usecases.batch", (Iso8583SimError,)),
    "InvalidAccountError": (
        InvalidAccountError,
        "iso8583sim.domain.authorizer",
        (Iso8583SimError, ValueError),
    ),
    "InvalidRequestError": (
        InvalidRequestError,
        "iso8583sim.domain.authorizer",
        (Iso8583SimError, ValueError),
    ),
    "RechargeRequestError": (
        RechargeRequestError,
        "iso8583sim.domain.recharge_messages",
        (Iso8583SimError, ValueError),
    ),
    "_LoteExit": (_LoteExit, "iso8583sim.app.cli", (Iso8583SimError,)),
}

SRC_ROOT = Path(iso8583sim.__file__).resolve().parent
MOVED_MODULES = ("batch", "export", "export_reversals", "reversals")


def _raise(name: str) -> None:
    raise AssertionError(f"No se pudo importar {name} al recorrer el paquete")


def _walk_module_names() -> list[str]:
    names = ["iso8583sim"]
    for info in pkgutil.walk_packages(iso8583sim.__path__, "iso8583sim.", onerror=_raise):
        names.append(info.name)
    return names


def _defined_exceptions() -> dict[tuple[str, str], type]:
    """Clases de excepción definidas (no importadas) en cada módulo del paquete."""
    found: dict[tuple[str, str], type] = {}
    for name in _walk_module_names():
        module = importlib.import_module(name)
        for attr, obj in vars(module).items():
            if (
                inspect.isclass(obj)
                and issubclass(obj, BaseException)
                and obj.__module__ == module.__name__
            ):
                found[(name, attr)] = obj
    return found


def test_walk_finds_the_known_modules_and_subpackages() -> None:
    names = set(_walk_module_names())
    assert {
        "iso8583sim.shared.errors",
        "iso8583sim.features.codec.errors",
        "iso8583sim.features.generation.errors",
        "iso8583sim.features.export.jsonl",
        "iso8583sim.usecases.batch",
        "iso8583sim.domain.authorizer",
        "iso8583sim.domain.reversals",
        "iso8583sim.app.cli",
    } <= names


def test_every_exception_defined_in_the_package_inherits_the_root() -> None:
    defined = _defined_exceptions()
    # No debe pasar en vacío: la raíz y las seis clases de la tabla aparecen por nombre y módulo.
    assert ("iso8583sim.shared.errors", "Iso8583SimError") in defined
    for name, (_cls, module, _bases) in EXPECTED_BASES.items():
        assert (module, name) in defined, f"el recorrido no encontró {module}.{name}"
    assert len(defined) >= 7
    offenders = [
        f"{module}.{attr}"
        for (module, attr), cls in defined.items()
        if not issubclass(cls, Iso8583SimError)
    ]
    assert offenders == []


@pytest.mark.parametrize("name", sorted(EXPECTED_BASES))
def test_exact_bases_in_order(name: str) -> None:
    cls, module, bases = EXPECTED_BASES[name]
    assert cls.__bases__ == bases
    assert cls.__module__ == module
    assert cls.__name__ == name


@pytest.mark.parametrize("name", sorted(EXPECTED_BASES))
def test_every_own_error_is_caught_by_the_root(name: str) -> None:
    cls = EXPECTED_BASES[name][0]
    assert issubclass(cls, Iso8583SimError)
    try:
        raise cls.__new__(cls)
    except Iso8583SimError:
        pass


@pytest.mark.parametrize("name", ["CodecError", "InvalidParameterError", "InvalidAccountError", "InvalidRequestError"])
def test_value_error_errors_keep_value_error(name: str) -> None:
    assert issubclass(EXPECTED_BASES[name][0], ValueError)


@pytest.mark.parametrize("name", ["ExportError", "BatchError"])
def test_non_value_error_errors_stay_outside_value_error(name: str) -> None:
    assert not issubclass(EXPECTED_BASES[name][0], ValueError)


def test_root_is_a_direct_subclass_of_exception() -> None:
    assert Iso8583SimError.__bases__ == (Exception,)
    assert not issubclass(Iso8583SimError, ValueError)


def test_root_is_public_api_of_shared() -> None:
    import iso8583sim.shared as shared
    from iso8583sim.shared.errors import Iso8583SimError as defined_root

    assert shared.Iso8583SimError is defined_root
    assert shared.__all__ == ["Iso8583SimError"]
    assert Iso8583SimError.__module__ == "iso8583sim.shared.errors"


def test_old_app_paths_no_longer_exist_and_new_ones_do() -> None:
    for module in MOVED_MODULES:
        assert importlib.util.find_spec("iso8583sim.usecases." + module) is not None
        assert importlib.util.find_spec("iso8583sim.app." + module) is None
    assert importlib.util.find_spec("iso8583sim.usecases.authorizer") is None
    assert importlib.util.find_spec("iso8583sim.domain.authorizer") is not None


def test_layer_directories_have_the_expected_files() -> None:
    def py_files(sub: str) -> set[str]:
        return {p.name for p in (SRC_ROOT / sub).glob("*.py")}

    assert py_files("app") == {"__init__.py", "cli.py", "main.py"}
    assert py_files("usecases") == {"__init__.py", "batch_authorization.py", "fraud.py"} | {m + ".py" for m in MOVED_MODULES}
    assert py_files("domain") == {"__init__.py", "accounts.py", "authorizer.py", "batch.py", "fraud.py", "recharge_messages.py", "recharges.py", "reversals.py"}
    assert py_files("shared") == {"__init__.py", "errors.py"}
