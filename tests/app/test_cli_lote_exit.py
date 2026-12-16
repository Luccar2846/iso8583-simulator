"""Pruebas de ``_LoteExit`` y de la forma de ``_run_lote`` (spec 026)."""

import ast
import inspect
import textwrap

import pytest

from iso8583sim.app import cli
from iso8583sim.shared import Iso8583SimError

BASE = ["lote", "--semilla", "1", "--cantidad", "5", "--inicio", "2026-03-01"]


def _boom(*_args, **_kwargs):
    raise AssertionError("no debía llamarse")


def _run(argv, capsys):
    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# ---------- la clase ----------


def test_class_bases_and_module():
    assert cli._LoteExit.__bases__ == (Iso8583SimError,)
    assert cli._LoteExit.__module__ == "iso8583sim.app.cli"
    assert not issubclass(cli._LoteExit, ValueError)
    assert cli._LoteExit.__doc__


def test_class_attributes():
    exc = cli._LoteExit(3, "mensaje")
    assert exc.code == 3
    assert str(exc) == "mensaje"
    assert exc.args == ("mensaje",)
    named = cli._LoteExit(code=4, message="m")
    assert (named.code, str(named), named.args) == (4, "m", ("m",))


# ---------- _run_lote convierte ----------


@pytest.mark.parametrize("code", [2, 3, 4])
@pytest.mark.parametrize("step", ["_generate", "_export"])
def test_run_lote_converts_exit(step, code, tmp_path, monkeypatch, capsys):
    out = tmp_path / "lote.jsonl"
    if step == "_export":
        monkeypatch.setattr(cli, "_generate", lambda args: ((), ()))

    def raiser(*_args, **_kwargs):
        raise cli._LoteExit(code, "falla simulada")

    monkeypatch.setattr(cli, step, raiser)
    got, stdout, stderr = _run([*BASE, "--salida", str(out)], capsys)
    assert got == code
    assert stdout == ""
    assert stderr == "error: falla simulada\n"
    assert not out.exists()


# ---------- el orden corta ----------


def test_argument_error_stops_before_generate(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_argument_error", lambda args: "uso")
    monkeypatch.setattr(cli, "_generate", _boom)
    monkeypatch.setattr(cli, "_first_destination_error", _boom)
    monkeypatch.setattr(cli, "_export", _boom)
    got, stdout, stderr = _run([*BASE, "--salida", str(tmp_path / "a")], capsys)
    assert (got, stdout, stderr) == (2, "", "error: uso\n")


def test_empty_argument_message_still_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_argument_error", lambda args: "")
    monkeypatch.setattr(cli, "_generate", _boom)
    got, _, stderr = _run([*BASE, "--salida", str(tmp_path / "a")], capsys)
    assert (got, stderr) == (2, "error: \n")


def test_destination_error_stops_before_export(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_generate", lambda args: ((), ()))
    monkeypatch.setattr(cli, "_first_destination_error", lambda args: "destino")
    monkeypatch.setattr(cli, "_export", _boom)
    got, stdout, stderr = _run([*BASE, "--salida", str(tmp_path / "a")], capsys)
    assert (got, stdout, stderr) == (3, "", "error: destino\n")


def test_empty_destination_message_still_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_generate", lambda args: ((), ()))
    monkeypatch.setattr(cli, "_first_destination_error", lambda args: "")
    monkeypatch.setattr(cli, "_export", _boom)
    got, _, stderr = _run([*BASE, "--salida", str(tmp_path / "a")], capsys)
    assert (got, stderr) == (3, "error: \n")


def test_generate_failure_stops_before_destination(tmp_path, monkeypatch, capsys):
    def raiser(args):
        raise cli._LoteExit(4, "lote")

    monkeypatch.setattr(cli, "_generate", raiser)
    monkeypatch.setattr(cli, "_first_destination_error", _boom)
    monkeypatch.setattr(cli, "_export", _boom)
    got, _, stderr = _run([*BASE, "--salida", str(tmp_path / "a")], capsys)
    assert (got, stderr) == (4, "error: lote\n")


def test_stdout_printed_only_after_export(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_generate", lambda args: ((), ()))
    monkeypatch.setattr(cli, "_first_destination_error", lambda args: None)
    monkeypatch.setattr(cli, "_export", lambda args, r, v: ["uno", "dos"])
    got, stdout, stderr = _run([*BASE, "--salida", str(tmp_path / "a")], capsys)
    assert (got, stdout, stderr) == (0, "uno\ndos\n", "")


# ---------- traducción por paso ----------


def test_steps_translate_own_exceptions(tmp_path, monkeypatch, capsys):
    from iso8583sim.features.export import ExportError
    from iso8583sim.features.generation import InvalidParameterError
    from iso8583sim.usecases.batch import BatchError

    argv = [*BASE, "--salida", str(tmp_path / "a"), "--reversos-salida", str(tmp_path / "b"),
            "--reversos-por-mil", "100"]
    records = ()
    cases = [
        ("generate_batch", InvalidParameterError("p"), 2),
        ("generate_batch", BatchError("b", 1, 0), 4),
        ("generate_reversals", InvalidParameterError("p"), 2),
        ("generate_reversals", BatchError("b", 1, 0), 4),
        ("export_batch_jsonl", ExportError("e"), 3),
        ("export_reversals_jsonl", ExportError("e"), 3),
    ]
    for name, error, expected in cases:
        monkeypatch.undo()
        monkeypatch.setattr(cli, "generate_batch", lambda *a: records)
        monkeypatch.setattr(cli, "generate_reversals", lambda *a: ())
        monkeypatch.setattr(cli, "export_batch_jsonl", lambda *a, **k: 0)

        def raiser(*_a, _e=error, **_k):
            raise _e

        monkeypatch.setattr(cli, name, raiser)
        got, stdout, stderr = _run(argv, capsys)
        assert (got, stdout, stderr) == (expected, "", f"error: {error}\n"), name


def test_exception_outside_its_step_goes_to_main(tmp_path, monkeypatch, capsys):
    from iso8583sim.features.export import ExportError
    from iso8583sim.features.generation import InvalidParameterError

    def export_fails(*_a, **_k):
        raise InvalidParameterError("fuera")

    monkeypatch.setattr(cli, "export_batch_jsonl", export_fails)
    got, _, stderr = _run([*BASE, "--salida", str(tmp_path / "a")], capsys)
    assert (got, stderr) == (5, "error: fuera\n")

    def generate_fails(*_a, **_k):
        raise ExportError("fuera")

    monkeypatch.setattr(cli, "generate_batch", generate_fails)
    got, _, stderr = _run([*BASE, "--salida", str(tmp_path / "b")], capsys)
    assert (got, stderr) == (5, "error: fuera\n")


# ---------- la forma ----------


def _body():
    source = textwrap.dedent(inspect.getsource(cli._run_lote))
    return ast.parse(source).body[0].body


def _returns(nodes):
    return [n for node in nodes for n in ast.walk(node) if isinstance(n, ast.Return)]


def test_run_lote_shape():
    body = _body()
    tries = [n for node in body for n in ast.walk(node) if isinstance(n, ast.Try)]
    assert len(tries) == 1
    (try_node,) = tries
    assert try_node in body
    assert try_node.orelse == [] and try_node.finalbody == []
    assert len(try_node.handlers) == 1
    handler = try_node.handlers[0]
    assert isinstance(handler.type, ast.Name) and handler.type.id == "_LoteExit"
    assert len(_returns(body)) == 2
    assert len(_returns(handler.body)) == 1
    last = body[-1]
    assert isinstance(last, ast.Return)
    assert isinstance(last.value, ast.Name) and last.value.id == "EXIT_OK"


def test_only_run_lote_catches_lote_exit():
    tree = ast.parse(inspect.getsource(cli))
    catchers = set()
    for func in ast.walk(tree):
        if not isinstance(func, ast.FunctionDef):
            continue
        for node in ast.walk(func):
            if isinstance(node, ast.ExceptHandler) and isinstance(node.type, ast.Name):
                if node.type.id in {"_LoteExit", "Iso8583SimError", "Exception", "BaseException"}:
                    catchers.add((func.name, node.type.id))
                if node.type.id == "ValueError":
                    catchers.add((func.name, "ValueError"))
    assert ("_run_lote", "_LoteExit") in catchers
    assert {n for n, t in catchers if t == "_LoteExit"} == {"_run_lote"}
    assert {n for n, _ in catchers} <= {"_run_lote", "main", "_parse_date", "_same_destination"}
