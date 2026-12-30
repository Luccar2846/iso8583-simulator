"""Capa ``domain``: nombres por módulo, ``__init__`` solo con docstring, sin E/S por llamadas.

Complementa a los canarios (``test_contracts_canary.py``) con comprobaciones que el linter de
imports no ve: dónde vive cada definición, que ``domain/__init__`` no reexporte nada, que el
dominio no llame a funciones integradas de E/S y que la configuración de los contratos nuevos
conserve sus listas exactas.
"""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "src" / "iso8583sim"

EXPECTED_NAMES = {
    "domain/batch.py": {
        "REQUEST_MTI",
        "RESPONSE_MTI",
        "APPROVED",
        "FraudLabel",
        "BatchRecord",
        "transaction_to_messages",
    },
    "domain/fraud.py": {
        "ATYPICAL_AMOUNT",
        "ATYPICAL_MIN_RATIO",
        "ATYPICAL_MAX_RATIO",
        "BURST",
        "BURST_WINDOW",
        "BURST_MIN_SIZE",
        "BURST_MAX_SIZE",
        "MAX_FRAUD_PER_MILLE",
        "NOT_FRAUD",
        "FraudRates",
        "atypical_threshold",
        "choose_frauds",
        "atypical_record",
        "_burst_followers",
        "choose_bursts",
        "burst_record",
    },
    "domain/recharge_messages.py": {
        "RechargeRequestError",
        "RechargeAnswer",
        "RechargeResponder",
        "_RESPONSE_MTI",
        "_COPIED_FIELDS",
        "_KINDS",
        "_ORIGINAL_MTI",
        "_NO_TRACE",
        "_check_request",
        "_read_operation",
        "_read_reversal",
    },
    "domain/recharges.py": {
        "Cause",
        "OperationKind",
        "NEUTRAL_CODES",
        "MAX_OPERATION_AMOUNT",
        "_DAYS_IN_MONTH",
        "Subscriber",
        "Package",
        "Catalog",
        "Operation",
        "Reversal",
        "_is_int",
        "_is_text",
        "_is_digits",
        "_bad_code",
        "response_codes",
        "_subscribers_ok",
        "_packages_ok",
        "_amounts_ok",
        "_merchants_ok",
        "_check_catalog",
        "_operation_field_ok",
        "_check_operation",
        "_check_fault",
        "_check_reversal",
        "_valid_date",
        "_valid_time",
        "_datetime_is_valid",
        "_original_key",
        "Platform",
    },
    "domain/reversals.py": {
        "REVERSAL_REQUEST_MTI",
        "REVERSAL_RESPONSE_MTI",
        "RETRY_REQUEST_MTI",
        "RETRY_RESPONSE_MTI",
        "VOID_CAUSE",
        "TIMEOUT_CAUSE",
        "RETRY_CAUSE",
        "MAX_RETRIES",
        "VOID_DELAY",
        "TIMEOUT_DELAY",
        "RETRY_DELAY",
        "DELAYS",
        "REVERSAL_RESPONSE_CODE",
        "MAX_PER_MILLE",
        "_COPIED_FIELDS",
        "_FORWARDING_INSTITUTION",
        "ReversalRecord",
        "link_field",
        "reversal_stan",
        "attempt_moment",
        "reversal_fields",
        "reversal_pair",
        "choose_reversals",
    },
    "domain/accounts.py": {
        "ACCOUNT_STATUS_WEIGHTS",
        "ECOM_ENABLED_PER_MIL",
        "ATM_DAILY_LIMITS",
        "MIN_AVAILABLE",
        "EXPECTED_TICKET",
        "HEADROOM_MEDIAN",
        "HEADROOM_SIGMA",
        "_STATUSES",
        "_CUM_WEIGHTS",
        "build_accounts",
    },
    "usecases/batch.py": {"BatchError", "round_trip", "generate_batch"},
    "usecases/fraud.py": {"_validate_rates", "inject_fraud"},
    "usecases/reversals.py": {"_validate", "_checked", "generate_reversals"},
    "usecases/batch_authorization.py": {"authorize_batch", "generate_authorized_batch"},
}

FORBIDDEN_CALLS = {"open", "print", "input", "breakpoint", "exec", "eval", "compile", "__import__"}


def _tree(relative: str) -> ast.Module:
    return ast.parse((PACKAGE / relative).read_text(encoding="utf-8"))


def _top_level_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                names.update(n.id for n in ast.walk(target) if isinstance(n, ast.Name))
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            names.update(n.id for n in ast.walk(node.target) if isinstance(n, ast.Name))
    return names


@pytest.mark.parametrize("relative", sorted(EXPECTED_NAMES))
def test_module_defines_exactly_its_names(relative: str) -> None:
    assert _top_level_names(_tree(relative)) == EXPECTED_NAMES[relative]


def test_domain_init_is_only_a_docstring() -> None:
    body = _tree("domain/__init__.py").body
    assert len(body) == 1
    node = body[0]
    assert isinstance(node, ast.Expr)
    assert isinstance(node.value, ast.Constant)
    assert isinstance(node.value.value, str)


def test_domain_and_usecases_files_are_exactly_the_expected() -> None:
    domain = {p.name for p in (PACKAGE / "domain").glob("*.py")}
    assert domain == {
        "__init__.py",
        "accounts.py",
        "authorizer.py",
        "batch.py",
        "fraud.py",
        "recharge_messages.py",
        "recharges.py",
        "reversals.py",
    }
    usecases = {p.name for p in (PACKAGE / "usecases").glob("*.py")}
    assert usecases == {
        "__init__.py",
        "batch.py",
        "batch_authorization.py",
        "export.py",
        "export_reversals.py",
        "fraud.py",
        "reversals.py",
    }


def test_usecases_do_not_reexport_domain_names() -> None:
    # ``usecases`` no define nada del dominio: sus nombres de nivel superior son los de la tabla.
    for relative in ("usecases/batch.py", "usecases/reversals.py", "usecases/batch_authorization.py"):
        assert _top_level_names(_tree(relative)) == EXPECTED_NAMES[relative]
        assert not any(
            isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "__all__" for t in n.targets)
            for n in _tree(relative).body
        )


def test_usecases_keep_encode_and_decode_at_module_level() -> None:
    # Las pruebas sustituyen ``encode`` y ``decode`` en ``usecases.batch``, el único caso de uso que
    # los importa: los demás usan ``round_trip`` (spec 031).
    importers = {
        path.name
        for path in (PACKAGE / "usecases").glob("*.py")
        for node in ast.walk(_tree(f"usecases/{path.name}"))
        if isinstance(node, ast.ImportFrom)
        and (node.module or "").startswith("iso8583sim.features.codec")
        and {"encode", "decode"} & {alias.name for alias in node.names}
    }
    assert importers == {"batch.py"}
    names = {a.name for n in _tree("usecases/batch.py").body if isinstance(n, ast.ImportFrom) for a in n.names}
    assert {"encode", "decode"} <= names


def _called_builtins(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        f"{path.name}:{node.lineno}:{node.func.id}"
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in FORBIDDEN_CALLS
    ]


def test_domain_codec_and_generation_do_not_call_io_builtins() -> None:
    files = [
        path
        for folder in ("domain", "features/codec", "features/generation")
        for path in (PACKAGE / folder).rglob("*.py")
    ]
    assert len(files) >= 15
    offenders = [call for path in files for call in _called_builtins(path)]
    assert offenders == []


def test_io_call_detector_flags_each_forbidden_builtin(tmp_path: Path) -> None:
    for name in sorted(FORBIDDEN_CALLS):
        sample = tmp_path / f"{name.strip('_')}.py"
        sample.write_text(f"def f():\n    return {name}('x')\n", encoding="utf-8")
        assert _called_builtins(sample) == [f"{sample.name}:2:{name}"]
    clean = tmp_path / "clean.py"
    clean.write_text("def f():\n    return len('x')\n", encoding="utf-8")
    assert _called_builtins(clean) == []


def _contracts() -> dict[str, dict]:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    importlinter = config["tool"]["importlinter"]
    assert importlinter["root_package"] == "iso8583sim"
    assert importlinter["include_external_packages"] is True
    return {contract["name"]: contract for contract in importlinter["contracts"]}


def test_contract_configuration_keeps_exact_lists() -> None:
    contracts = _contracts()
    assert list(contracts) == [
        "Capas del paquete",
        "Features independientes",
        "Casos de uso por capas",
        "Dominio por capas",
        "Autorizador solo depende del codec",
        "Reversos no dependen de ninguna exportacion",
        "Autorizacion del lote no depende de ninguna exportacion",
        "Dominio sin E/S",
    ]
    assert contracts["Capas del paquete"]["layers"] == [
        "app",
        "usecases",
        "domain",
        "features",
        "shared",
    ]
    assert contracts["Casos de uso por capas"]["layers"] == [
        "export | export_reversals",
        "reversals | batch_authorization",
        "fraud",
        "batch",
    ]
    assert contracts["Dominio por capas"]["containers"] == ["iso8583sim.domain"]
    assert contracts["Dominio por capas"]["layers"] == [
        "recharge_messages",
        "reversals | accounts | fraud | recharges",
        "batch | authorizer",
    ]
    assert contracts["Autorizador solo depende del codec"]["source_modules"] == [
        "iso8583sim.domain.authorizer"
    ]
    assert contracts["Autorizador solo depende del codec"]["forbidden_modules"] == [
        "iso8583sim.features.generation",
        "iso8583sim.features.export",
    ]
    assert contracts["Reversos no dependen de ninguna exportacion"]["source_modules"] == [
        "iso8583sim.usecases.reversals"
    ]
    assert contracts["Autorizacion del lote no depende de ninguna exportacion"][
        "source_modules"
    ] == ["iso8583sim.usecases.batch_authorization"]
    no_io = contracts["Dominio sin E/S"]
    assert no_io["type"] == "forbidden"
    assert no_io["source_modules"] == [
        "iso8583sim.domain",
        "iso8583sim.features.codec",
        "iso8583sim.features.generation",
    ]
    assert no_io["forbidden_modules"] == [
        "os",
        "io",
        "sys",
        "pathlib",
        "tempfile",
        "socket",
        "fastapi",
        "uvicorn",
        "iso8583sim.features.export",
    ]
