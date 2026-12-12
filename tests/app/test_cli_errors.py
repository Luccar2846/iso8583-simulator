"""Pruebas de los errores de la CLI (spec 020, DEF-001): destinos, ventana y frontera de errores."""

import os
import subprocess
import sys
import traceback
from pathlib import Path

import pytest

from iso8583sim.app import cli
from iso8583sim.features.export import ExportError
from iso8583sim.features.generation import InvalidParameterError
from iso8583sim.shared import Iso8583SimError
from iso8583sim.usecases.batch import BatchError, generate_batch
from iso8583sim.usecases.reversals import generate_reversals

BASE = ["lote", "--semilla", "1", "--cantidad", "5", "--inicio", "2026-03-01"]


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Directorio actual y log dentro de ``tmp_path``: nada se escribe en el repositorio."""
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setenv(cli.LOG_DIR_ENV, str(tmp_path / "logs"))
    return work


def logs(tmp_path):
    directory = tmp_path / "logs"
    return sorted(directory.iterdir()) if directory.is_dir() else []


def run(argv, capsys):
    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def one_line(err):
    assert err.endswith("\n") and err.count("\n") == 1
    return err[:-1]


# ---------- constantes ----------


def test_constants():
    assert cli.EXIT_UNEXPECTED == 5
    assert cli.EXIT_INTERNAL == 1
    assert cli.LOG_DIR_ENV == "ISO8583SIM_LOG_DIR"
    assert "5" in cli.__doc__ and "1" in cli.__doc__


# ---------- destinos ----------


def test_empty_destination(tmp_path, capsys):
    code, out, err = run(BASE + ["--salida", ""], capsys)
    assert (code, out) == (3, "")
    assert err == "error: el destino no puede estar vacío\n"


def test_nul_destination(capsys):
    code, out, err = run(BASE + ["--salida", "a\x00b"], capsys)
    assert (code, out) == (3, "")
    assert err == "error: el destino contiene el carácter NUL: 'a\\x00b'\n"


def test_long_name_destination(tmp_path, capsys):
    name = "x" * 300
    code, out, err = run(BASE + ["--salida", name], capsys)
    assert (code, out) == (3, "")
    line = one_line(err)
    assert line.startswith(f"error: el destino no es utilizable: {name!r}: ")
    assert "File name too long" in line
    assert logs(tmp_path) == []


def test_existing_checks_unchanged(tmp_path, capsys):
    code, _, err = run(BASE + ["--salida", "no/existe/f.jsonl"], capsys)
    assert (code, err) == (3, "error: el directorio padre no existe: no/existe/f.jsonl\n")
    Path("e.jsonl").write_text("x")
    code, _, err = run(BASE + ["--salida", "e.jsonl"], capsys)
    assert (code, err) == (
        3,
        "error: el destino ya existe y no se puede sobrescribir: e.jsonl\n",
    )


def test_unusable_reversals_destination_writes_nothing(tmp_path, capsys):
    rev = ["--reversos-salida", "r" * 300, "--reversos-por-mil", "100"]
    code, out, err = run(BASE + ["--salida", "l.jsonl"] + rev, capsys)
    assert (code, out) == (3, "")
    assert err.startswith("error: el destino no es utilizable: ")
    assert not Path("l.jsonl").exists()
    assert os.listdir(".") == []


def test_empty_and_nul_reversals_destination(capsys):
    rev = ["--reversos-por-mil", "100"]
    code, _, err = run(BASE + ["--salida", "l.jsonl", "--reversos-salida", ""] + rev, capsys)
    assert (code, err) == (3, "error: el destino no puede estar vacío\n")
    code, _, err = run(BASE + ["--salida", "l.jsonl", "--reversos-salida", "a\x00"] + rev, capsys)
    assert (code, err) == (3, "error: el destino contiene el carácter NUL: 'a\\x00'\n")
    assert os.listdir(".") == []


def test_nul_reversals_destination_does_not_break_same_destination_check(capsys):
    argv = BASE + ["--salida", "l.jsonl", "--reversos-salida", "a\x00b", "--reversos-por-mil", "1"]
    code, _, err = run(argv, capsys)
    assert code == 3 and "NUL" in err


def test_same_destination_still_wins_over_empty(capsys):
    argv = BASE + ["--salida", "", "--reversos-salida", "", "--reversos-por-mil", "1"]
    code, _, err = run(argv, capsys)
    assert (code, err) == (2, "error: --salida y --reversos-salida son el mismo destino\n")


def test_same_destination_unresolvable_is_not_same(monkeypatch, capsys):
    def boom(self, *args, **kwargs):
        raise OSError("sin resolver")

    monkeypatch.setattr(Path, "resolve", boom)
    argv = BASE + ["--salida", "l.jsonl", "--reversos-salida", "r.jsonl", "--reversos-por-mil", "1"]
    code, out, _ = run(argv, capsys)
    assert code == 0 and out.startswith("lote: 5")


def test_same_destination_value_error_is_not_same(monkeypatch, capsys):
    def boom(self, *args, **kwargs):
        raise ValueError("embedded null")

    monkeypatch.setattr(Path, "resolve", boom)
    argv = BASE + ["--salida", "l.jsonl", "--reversos-salida", "l.jsonl", "--reversos-por-mil", "1"]
    code, _, err = run(argv, capsys)
    assert code == 3 and "mismo destino" not in err


# ---------- ventana ----------


def test_window_out_of_limit_is_usage_error(capsys):
    argv = ["lote", "--semilla", "1", "--cantidad", "5", "--inicio", "9999-12-31",
            "--dias", "31", "--salida", "o.jsonl"]
    code, out, err = run(argv, capsys)
    assert (code, out) == (2, "")
    assert err == "error: la ventana debe terminar a más tardar el 9999-12-30\n"
    assert not Path("o.jsonl").exists()


def test_last_day_with_max_reversals_succeeds(capsys):
    argv = ["lote", "--semilla", "1", "--cantidad", "20000", "--inicio", "9999-12-30",
            "--dias", "1", "--salida", "l.jsonl", "--reversos-salida", "r.jsonl",
            "--reversos-por-mil", "1000", "--timeout-por-mil", "1000",
            "--reintento-por-mil", "1000"]
    code, out, err = run(argv, capsys)
    assert (code, err) == (0, "")
    assert out.startswith("lote: 20000")


# ---------- frontera ----------


class Custom(Iso8583SimError):
    pass


def patch_generate(monkeypatch, exc):
    def fail(*args, **kwargs):
        raise exc

    monkeypatch.setattr(cli, "generate_batch", fail)


def test_unmapped_own_error_is_5(tmp_path, monkeypatch, capsys):
    patch_generate(monkeypatch, Custom("algo propio"))
    code, out, err = run(BASE + ["--salida", "l.jsonl"], capsys)
    assert (code, out, err) == (5, "", "error: algo propio\n")
    assert logs(tmp_path) == []


def test_export_error_from_generation_is_unmapped(monkeypatch, capsys):
    patch_generate(monkeypatch, ExportError("mal sitio"))
    code, _, err = run(BASE + ["--salida", "l.jsonl"], capsys)
    assert (code, err) == (5, "error: mal sitio\n")


def test_invalid_parameter_from_export_is_unmapped(monkeypatch, capsys):
    def fail(*args, **kwargs):
        raise InvalidParameterError("param", parameter="x")

    monkeypatch.setattr(cli, "export_batch_jsonl", fail)
    code, _, err = run(BASE + ["--salida", "l.jsonl"], capsys)
    assert (code, err) == (5, "error: param\n")


def test_mapped_errors_unchanged(monkeypatch, capsys):
    patch_generate(monkeypatch, BatchError(1, 5, 0))
    assert run(BASE + ["--salida", "l.jsonl"], capsys)[0] == 4
    patch_generate(monkeypatch, InvalidParameterError("p", parameter="days"))
    assert run(BASE + ["--salida", "l.jsonl"], capsys)[:3:2] == (2, "error: p\n")

    def fail(*args, **kwargs):
        raise ExportError("disco")

    monkeypatch.setattr(cli, "generate_batch", generate_batch)
    monkeypatch.setattr(cli, "export_batch_jsonl", fail)
    assert run(BASE + ["--salida", "l.jsonl"], capsys)[:3:2] == (3, "error: disco\n")


def test_reversals_failures_use_the_reversal_names(monkeypatch, capsys):
    def fail(*args, **kwargs):
        raise KeyError("k")

    monkeypatch.setattr(cli, "generate_reversals", fail)
    argv = BASE + ["--salida", "l.jsonl", "--reversos-salida", "r.jsonl", "--reversos-por-mil", "1"]
    assert run(argv, capsys)[0] == 1
    monkeypatch.setattr(cli, "generate_reversals", generate_reversals)
    monkeypatch.setattr(cli, "export_reversals_jsonl", fail)
    assert run(argv, capsys)[0] == 1


def test_bug_exits_1_with_one_line_and_log(tmp_path, monkeypatch, capsys):
    exc = RuntimeError("se rompió")
    patch_generate(monkeypatch, exc)
    code, out, err = run(BASE + ["--salida", "l.jsonl"], capsys)
    assert (code, out) == (1, "")
    files = logs(tmp_path)
    assert len(files) == 1
    assert files[0].name.startswith("error-") and files[0].name.endswith(".log")
    assert one_line(err) == (
        f"error: interno (no previsto): RuntimeError: se rompió; detalle en {files[0]}"
    )
    assert "Traceback" not in err
    content = files[0].read_text(encoding="utf-8")
    assert content == "".join(traceback.format_exception(exc))
    assert content.startswith("Traceback")


def test_each_bug_makes_a_new_log(tmp_path, monkeypatch, capsys):
    patch_generate(monkeypatch, RuntimeError("a"))
    run(BASE + ["--salida", "l.jsonl"], capsys)
    run(BASE + ["--salida", "l.jsonl"], capsys)
    assert len(logs(tmp_path)) == 2


def test_oserror_from_export_is_a_bug_not_3(tmp_path, monkeypatch, capsys):
    def fail(*args, **kwargs):
        raise OSError("disco raro")

    monkeypatch.setattr(cli, "export_batch_jsonl", fail)
    code, _, err = run(BASE + ["--salida", "l.jsonl"], capsys)
    assert code == 1 and "OSError: disco raro" in err
    assert len(logs(tmp_path)) == 1


def test_log_dir_with_missing_parents_is_created(tmp_path, monkeypatch, capsys):
    deep = tmp_path / "a" / "b" / "c"
    monkeypatch.setenv(cli.LOG_DIR_ENV, str(deep))
    patch_generate(monkeypatch, RuntimeError("x"))
    code, _, err = run(BASE + ["--salida", "l.jsonl"], capsys)
    assert code == 1
    assert len(list(deep.iterdir())) == 1
    assert str(deep) in err


def test_default_log_dir(tmp_path, monkeypatch, capsys):
    import tempfile

    monkeypatch.delenv(cli.LOG_DIR_ENV)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "tmpx"))
    patch_generate(monkeypatch, RuntimeError("x"))
    code, _, err = run(BASE + ["--salida", "l.jsonl"], capsys)
    assert code == 1
    assert len(list((tmp_path / "tmpx" / "iso8583sim").iterdir())) == 1
    assert str(tmp_path / "tmpx" / "iso8583sim" / "error-") in err


def test_empty_variable_uses_default(tmp_path, monkeypatch, capsys):
    import tempfile

    monkeypatch.setenv(cli.LOG_DIR_ENV, "")
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "tmpy"))
    patch_generate(monkeypatch, RuntimeError("x"))
    code, _, _ = run(BASE + ["--salida", "l.jsonl"], capsys)
    assert code == 1
    assert len(list((tmp_path / "tmpy" / "iso8583sim").iterdir())) == 1
    assert os.listdir(".") == []


def test_log_not_writable_prints_traceback(tmp_path, monkeypatch, capsys):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setenv(cli.LOG_DIR_ENV, str(blocker / "sub"))
    exc = RuntimeError("falla")
    patch_generate(monkeypatch, exc)
    code, out, err = run(BASE + ["--salida", "l.jsonl"], capsys)
    assert (code, out) == (1, "")
    lines = err.splitlines()
    assert lines[-1] == "error: interno (no previsto): RuntimeError: falla; no se pudo escribir el log"
    assert err.startswith("".join(traceback.format_exception(exc)))
    assert "detalle en" not in err


def test_log_dir_is_a_file(tmp_path, monkeypatch, capsys):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setenv(cli.LOG_DIR_ENV, str(blocker))
    patch_generate(monkeypatch, RuntimeError("falla"))
    code, _, err = run(BASE + ["--salida", "l.jsonl"], capsys)
    assert code == 1 and err.endswith("; no se pudo escribir el log\n")


def test_mkstemp_failure_falls_back(monkeypatch, capsys):
    import tempfile

    def fail(*args, **kwargs):
        raise OSError("sin espacio")

    monkeypatch.setattr(tempfile, "mkstemp", fail)
    patch_generate(monkeypatch, RuntimeError("falla"))
    code, _, err = run(BASE + ["--salida", "l.jsonl"], capsys)
    assert code == 1 and err.endswith("; no se pudo escribir el log\n")


def test_multiline_message_is_joined(tmp_path, monkeypatch, capsys):
    patch_generate(monkeypatch, ValueError("uno\ndos\r\ntres"))
    code, _, err = run(BASE + ["--salida", "l.jsonl"], capsys)
    assert code == 1
    assert one_line(err).startswith("error: interno (no previsto): ValueError: uno dos tres; ")


def test_surrogates_are_escaped(tmp_path, monkeypatch, capsys):
    patch_generate(monkeypatch, ValueError("a\udcffb"))
    code, _, err = run(BASE + ["--salida", "l.jsonl"], capsys)
    assert code == 1
    assert one_line(err).startswith("error: interno (no previsto): ValueError: a\\udcffb; ")
    assert len(logs(tmp_path)) == 1


@pytest.mark.parametrize("exc", [KeyboardInterrupt, SystemExit(7)])
def test_base_exceptions_are_not_captured(tmp_path, monkeypatch, capsys, exc):
    patch_generate(monkeypatch, exc() if isinstance(exc, type) else exc)
    with pytest.raises((KeyboardInterrupt, SystemExit)):
        cli.main(BASE + ["--salida", "l.jsonl"])
    assert logs(tmp_path) == []


def test_argparse_errors_still_exit_2(capsys):
    with pytest.raises(SystemExit) as info:
        cli.main(["lote"])
    assert info.value.code == 2


# ---------- por proceso ----------


def proc(args, tmp_path):
    env = dict(os.environ, **{cli.LOG_DIR_ENV: str(tmp_path / "plogs")}, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(
        [sys.executable, "-m", "iso8583sim.app.cli", *args],
        capture_output=True, text=True, cwd=tmp_path / "work", env=env, check=False,
    )


@pytest.mark.parametrize(
    ("extra", "code"),
    [
        (["--inicio", "2026-03-01", "--salida", "x" * 300], 3),
        (["--inicio", "9999-12-31", "--dias", "31", "--salida", "o.jsonl"], 2),
        (["--inicio", "2026-03-01", "--salida", ""], 3),
    ],
)
def test_process_cases(tmp_path, extra, code):
    result = proc(["lote", "--semilla", "1", "--cantidad", "5", *extra], tmp_path)
    assert result.returncode == code
    assert result.stderr.startswith("error: ") and result.stderr.count("\n") == 1
    assert "Traceback" not in result.stderr
    assert not (tmp_path / "plogs").exists()
