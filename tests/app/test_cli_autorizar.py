"""Pruebas de ``iso8583sim lote --autorizar`` (spec 025)."""

import os
import subprocess
import sys
from datetime import datetime

import pytest

from iso8583sim.app import cli
from iso8583sim.domain.authorizer import InvalidAccountError, InvalidRequestError
from iso8583sim.features.generation import InvalidParameterError
from iso8583sim.usecases.batch import BatchError, generate_batch
from iso8583sim.usecases.batch_authorization import generate_authorized_batch
from iso8583sim.usecases.export import export_batch_jsonl
from iso8583sim.usecases.export_reversals import export_reversals_jsonl
from iso8583sim.usecases.reversals import generate_reversals

START = datetime(2026, 3, 1)
BASE = ["lote", "--semilla", "42", "--cantidad", "1500", "--inicio", "2026-03-01"]


def run(argv, capsys):
    try:
        code = cli.main(argv)
    except SystemExit as exc:
        code = exc.code
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def lib_bytes(tmp_path, records, seed, per_mille=None, timeout=0, retry=0):
    export_batch_jsonl(tmp_path / "ref_l.jsonl", records)
    reversals = None
    if per_mille is not None:
        reversals = generate_reversals(records, seed, per_mille, timeout, retry)
        export_reversals_jsonl(tmp_path / "ref_r.jsonl", reversals, schema_version=3)
        return (tmp_path / "ref_l.jsonl").read_bytes(), (tmp_path / "ref_r.jsonl").read_bytes()
    return (tmp_path / "ref_l.jsonl").read_bytes(), None


def tree(path):
    return sorted(p.name for p in path.iterdir())


# ---------- bytes frente a la biblioteca ----------


def test_bytes_equal_library(tmp_path, capsys):
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    code, stdout, stderr = run(
        BASE + ["--salida", str(out), "--reversos-salida", str(rev),
                "--reversos-por-mil", "80", "--timeout-por-mil", "20",
                "--reintento-por-mil", "30", "--autorizar"], capsys)
    assert (code, stderr) == (0, "")
    assert stdout.splitlines() == [
        f"lote: 1500 -> {out}", f"reversos: {stdout.splitlines()[1].split(': ')[1]}"]
    assert stdout.splitlines()[1].endswith(f" -> {rev}")
    records = generate_authorized_batch(42, 1500, START, 7)
    ref_l, ref_r = lib_bytes(tmp_path, records, 42, 80, 20, 30)
    assert out.read_bytes() == ref_l
    assert rev.read_bytes() == ref_r


def test_days_and_option_position(tmp_path, capsys):
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    code, stdout, _ = run(
        ["lote", "--autorizar", "--semilla", "9", "--cantidad", "300", "--inicio", "2026-01-05",
         "--dias", "3", "--salida", str(out), "--reversos-salida", str(rev),
         "--reversos-por-mil", "100"], capsys)
    assert code == 0
    assert stdout == f"lote: 300 -> {out}\nreversos: {stdout.split(': ')[2].split(' ->')[0]} -> {rev}\n"
    records = generate_authorized_batch(9, 300, datetime(2026, 1, 5), 3)
    ref_l, ref_r = lib_bytes(tmp_path, records, 9, 100)
    assert out.read_bytes() == ref_l
    assert rev.read_bytes() == ref_r


def test_lote_solo_stdout_exact(tmp_path, capsys):
    out = tmp_path / "l.jsonl"
    code, stdout, stderr = run(BASE + ["--salida", str(out), "--autorizar"], capsys)
    assert (code, stdout, stderr) == (0, f"lote: 1500 -> {out}\n", "")
    assert tree(tmp_path) == ["l.jsonl"]


def test_authorized_differs_from_plain(tmp_path, capsys):
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    assert run(BASE + ["--salida", str(a), "--autorizar"], capsys)[0] == 0
    assert run(BASE + ["--salida", str(b)], capsys)[0] == 0
    assert a.read_bytes() != b.read_bytes()
    assert b.read_bytes() == lib_bytes(tmp_path, generate_batch(42, 1500, START, 7), 42)[0]


# ---------- los reversos salen del lote autorizado ----------


def test_cancellations_come_from_authorized_batch(tmp_path, capsys):
    out_a, rev_a = tmp_path / "la.jsonl", tmp_path / "ra.jsonl"
    out_p, rev_p = tmp_path / "lp.jsonl", tmp_path / "rp.jsonl"
    extra = ["--reversos-por-mil", "80"]
    assert run(BASE + ["--salida", str(out_a), "--reversos-salida", str(rev_a), *extra,
                       "--autorizar"], capsys)[0] == 0
    assert run(BASE + ["--salida", str(out_p), "--reversos-salida", str(rev_p), *extra],
               capsys)[0] == 0
    authorized = generate_authorized_batch(42, 1500, START, 7)
    plain = generate_batch(42, 1500, START, 7)
    from_auth = generate_reversals(authorized, 42, 80, 0, 0)
    from_plain = generate_reversals(plain, 42, 80, 0, 0)
    set_a = {r.original_index for r in from_auth}
    assert set_a != {r.original_index for r in from_plain}
    assert all(authorized[i].response.fields[39] == "00" for i in set_a)
    assert rev_a.read_bytes() != rev_p.read_bytes()
    export_reversals_jsonl(tmp_path / "x.jsonl", from_auth, schema_version=3)
    assert rev_a.read_bytes() == (tmp_path / "x.jsonl").read_bytes()


# ---------- cableado: quien se llama ----------


def _spy(monkeypatch):
    calls = []
    real_plain, real_auth = cli.generate_batch, cli.generate_authorized_batch

    def plain(*args):
        calls.append("plain")
        return real_plain(*args)

    def auth(*args):
        calls.append("auth")
        return real_auth(*args)

    monkeypatch.setattr(cli, "generate_batch", plain)
    monkeypatch.setattr(cli, "generate_authorized_batch", auth)
    return calls


def test_without_flag_does_not_call_authorized(tmp_path, capsys, monkeypatch):
    calls = _spy(monkeypatch)
    args = ["lote", "--semilla", "1", "--cantidad", "20", "--inicio", "2026-03-01",
            "--salida", str(tmp_path / "l")]
    assert run(args, capsys)[0] == 0
    assert calls == ["plain"]


def test_with_flag_does_not_call_plain_from_cli(tmp_path, capsys, monkeypatch):
    calls = _spy(monkeypatch)
    args = ["lote", "--semilla", "1", "--cantidad", "20", "--inicio", "2026-03-01",
            "--salida", str(tmp_path / "l"), "--autorizar"]
    assert run(args, capsys)[0] == 0
    assert calls == ["auth"]


def test_arguments_passed_to_use_case(tmp_path, capsys, monkeypatch):
    seen = []
    real = cli.generate_authorized_batch

    def spy(*args):
        seen.append(args)
        return real(*args)

    monkeypatch.setattr(cli, "generate_authorized_batch", spy)
    args = ["lote", "--semilla", "-3", "--cantidad", "25", "--inicio", "2026-03-04", "--dias",
            "5", "--salida", str(tmp_path / "l"), "--autorizar"]
    assert run(args, capsys)[0] == 0
    assert seen == [(-3, 25, datetime(2026, 3, 4), 5, None)]


def test_flag_takes_no_value(tmp_path, capsys):
    out = tmp_path / "l"
    code, stdout, stderr = run(BASE + ["--salida", str(out), "--autorizar", "si"], capsys)
    assert code == 2
    assert stdout == ""
    assert tree(tmp_path) == []
    assert stderr != ""


# ---------- errores ----------


def _raiser(exc):
    def raiser(*args):
        raise exc

    return raiser


@pytest.mark.parametrize(
    "exc",
    [InvalidAccountError("cuenta mala", 3, "balance"), InvalidRequestError("peticion mala")],
)
def test_authorizer_errors_exit_5(tmp_path, capsys, monkeypatch, exc):
    monkeypatch.setattr(cli, "generate_authorized_batch", _raiser(exc))
    args = BASE + ["--salida", str(tmp_path / "l"), "--reversos-salida", str(tmp_path / "r"),
                   "--reversos-por-mil", "50", "--autorizar"]
    assert run(args, capsys) == (5, "", f"error: {exc}\n")
    assert tree(tmp_path) == []


def test_invalid_parameter_exit_2(tmp_path, capsys):
    args = ["lote", "--semilla", "1", "--cantidad", "0", "--inicio", "2026-03-01",
            "--salida", str(tmp_path / "l"), "--autorizar"]
    code, stdout, stderr = run(args, capsys)
    assert (code, stdout) == (2, "")
    assert stderr.startswith("error: ")
    assert tree(tmp_path) == []


def test_batch_error_exit_4(tmp_path, capsys, monkeypatch):
    exc = BatchError(1, 10, 2)
    monkeypatch.setattr(cli, "generate_authorized_batch", _raiser(exc))
    code, stdout, stderr = run(BASE + ["--salida", str(tmp_path / "l"), "--autorizar"], capsys)
    assert (code, stdout, stderr) == (4, "", f"error: {exc}\n")
    assert tree(tmp_path) == []


def test_parameter_error_from_use_case_exit_2(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "generate_authorized_batch", _raiser(InvalidParameterError("x")))
    assert run(BASE + ["--salida", str(tmp_path / "l"), "--autorizar"], capsys) == (
        2, "", "error: x\n")


# ---------- orden de validacion ----------


def _must_not_call(monkeypatch):
    def boom(*args):
        raise AssertionError("no debia llamarse")

    monkeypatch.setattr(cli, "generate_authorized_batch", boom)


def test_same_destination_wins_without_calling(tmp_path, capsys, monkeypatch):
    _must_not_call(monkeypatch)
    same = str(tmp_path / "x")
    code, stdout, stderr = run(
        BASE + ["--salida", same, "--reversos-salida", same, "--reversos-por-mil", "10",
                "--autorizar"], capsys)
    assert (code, stdout) == (2, "")
    assert stderr == "error: --salida y --reversos-salida son el mismo destino\n"


def test_usage_coherence_wins_without_calling(tmp_path, capsys, monkeypatch):
    _must_not_call(monkeypatch)
    code, _, stderr = run(
        BASE + ["--salida", str(tmp_path / "l"), "--timeout-por-mil", "5", "--autorizar"], capsys)
    assert code == 2
    assert "requiere" in stderr


def test_authorizer_error_beats_bad_destination(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "generate_authorized_batch", _raiser(InvalidRequestError("r")))
    code, _, stderr = run(
        BASE + ["--salida", str(tmp_path / "no" / "l"), "--autorizar"], capsys)
    assert (code, stderr) == (5, "error: r\n")


def test_bad_destination_with_flag_exit_3(tmp_path, capsys):
    code, stdout, stderr = run(
        BASE + ["--salida", str(tmp_path / "no" / "l"), "--autorizar"], capsys)
    assert (code, stdout) == (3, "")
    assert stderr.startswith("error: el directorio padre no existe")


def test_existing_destination_exit_3(tmp_path, capsys):
    out = tmp_path / "l"
    out.write_text("x")
    code, _, stderr = run(BASE + ["--salida", str(out), "--autorizar"], capsys)
    assert code == 3
    assert out.read_text() == "x"
    assert "ya existe" in stderr


# ---------- fallo de escritura de reversos: stdout vacio ----------


@pytest.mark.parametrize("flag", [[], ["--autorizar"]])
def test_reversal_write_failure_leaves_stdout_empty(tmp_path, capsys, monkeypatch, flag):
    from iso8583sim.features.export import ExportError

    def failing(*args, **kwargs):
        raise ExportError("fallo de escritura")

    monkeypatch.setattr(cli, "export_reversals_jsonl", failing)
    out = tmp_path / "l"
    args = ["lote", "--semilla", "1", "--cantidad", "60", "--inicio", "2026-03-01",
            "--salida", str(out), "--reversos-salida", str(tmp_path / "r"),
            "--reversos-por-mil", "100", *flag]
    code, stdout, stderr = run(args, capsys)
    assert (code, stdout) == (3, "")
    assert stderr == "error: fallo de escritura\n"
    assert out.exists()


# ---------- subproceso ----------


def test_subprocess_same_bytes(tmp_path):
    out = tmp_path / "l.jsonl"
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run(
        [sys.executable, "-m", "iso8583sim.app.cli", "lote", "--semilla", "5", "--cantidad", "80",
         "--inicio", "2026-02-01", "--salida", str(out), "--autorizar"],
        capture_output=True, text=True, env=env, check=False)
    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout == f"lote: 80 -> {out}\n"
    ref = lib_bytes(tmp_path, generate_authorized_batch(5, 80, datetime(2026, 2, 1), 7), 5)[0]
    assert out.read_bytes() == ref


def test_cli_has_no_noqa():
    source = cli.__loader__.get_source(cli.__name__)
    assert "noqa" not in source
