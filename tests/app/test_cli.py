"""Pruebas de la CLI ``iso8583sim lote`` (spec 017): bytes frente a la biblioteca, tabla de validación."""

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from iso8583sim.app import cli
from iso8583sim.usecases.batch import BatchError, generate_batch
from iso8583sim.usecases.export import export_batch_jsonl
from iso8583sim.usecases.export_reversals import export_reversals_jsonl
from iso8583sim.usecases.reversals import generate_reversals

BASE = ["lote", "--semilla", "42", "--cantidad", "400", "--inicio", "2026-03-01"]


def run(argv, capsys):
    """Ejecuta ``main`` y devuelve (código, stdout, stderr)."""
    try:
        code = cli.main(argv)
    except SystemExit as exc:
        code = exc.code
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def lib_files(tmp_path, seed, count, start, days, per_mille, timeout, retry):
    """Escribe con la biblioteca y devuelve (bytes del lote, bytes de reversos)."""
    records = generate_batch(seed, count, start, days)
    export_batch_jsonl(tmp_path / "ref_l.jsonl", records)
    reversals = generate_reversals(records, seed, per_mille, timeout, retry)
    export_reversals_jsonl(tmp_path / "ref_r.jsonl", reversals, schema_version=3)
    return (tmp_path / "ref_l.jsonl").read_bytes(), (tmp_path / "ref_r.jsonl").read_bytes()


def tree(path):
    return sorted(p.name for p in path.iterdir())


# ---------- éxito y bytes ----------


def test_lote_solo(tmp_path, capsys):
    out = tmp_path / "l.jsonl"
    code, stdout, stderr = run(["lote", "--semilla", "7", "--cantidad", "30",
                                "--inicio", "2026-01-05", "--salida", str(out)], capsys)
    assert (code, stderr) == (0, "")
    assert stdout == f"lote: 30 -> {out}\n"
    records = generate_batch(7, 30, datetime(2026, 1, 5), 7)
    export_batch_jsonl(tmp_path / "ref.jsonl", records)
    assert out.read_bytes() == (tmp_path / "ref.jsonl").read_bytes()
    assert tree(tmp_path) == ["l.jsonl", "ref.jsonl"]


def test_dias_se_pasa(tmp_path, capsys):
    out = tmp_path / "l.jsonl"
    code, _, _ = run(["lote", "--semilla", "7", "--cantidad", "50", "--inicio", "2026-01-05",
                      "--dias", "3", "--salida", str(out)], capsys)
    assert code == 0
    export_batch_jsonl(tmp_path / "ref.jsonl", generate_batch(7, 50, datetime(2026, 1, 5), 3))
    assert out.read_bytes() == (tmp_path / "ref.jsonl").read_bytes()
    export_batch_jsonl(tmp_path / "ref7.jsonl", generate_batch(7, 50, datetime(2026, 1, 5), 7))
    assert out.read_bytes() != (tmp_path / "ref7.jsonl").read_bytes()


def test_con_reintentos_y_sin_respuesta(tmp_path, capsys):
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    code, stdout, stderr = run(BASE + ["--salida", str(out), "--reversos-salida", str(rev),
                                       "--reversos-por-mil", "50", "--timeout-por-mil", "20",
                                       "--reintento-por-mil", "300"], capsys)
    assert (code, stderr) == (0, "")
    expected_l, expected_r = lib_files(tmp_path, 42, 400, datetime(2026, 3, 1), 7, 50, 20, 300)
    assert out.read_bytes() == expected_l
    assert rev.read_bytes() == expected_r
    n_rev = expected_r.count(b"\n")
    assert n_rev != 400 and n_rev > 0
    assert b'"schema_version":3' in expected_r
    assert b'"cause":"retry"' in expected_r
    assert b'"response":null' in expected_r
    assert stdout == f"lote: 400 -> {out}\nreversos: {n_rev} -> {rev}\n"


@pytest.mark.parametrize(
    "per_mille,timeout,retry",
    [(300, 0, 0), (0, 400, 0), (0, 700, 500), (123, 77, 911), (50, 20, 300)],
)
def test_magnitudes_distintas_no_se_cruzan(tmp_path, capsys, per_mille, timeout, retry):
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    code, stdout, _ = run(["lote", "--semilla", "9", "--cantidad", "250", "--inicio", "2026-06-10",
                           "--salida", str(out), "--reversos-salida", str(rev),
                           "--reversos-por-mil", str(per_mille), "--timeout-por-mil", str(timeout),
                           "--reintento-por-mil", str(retry)], capsys)
    assert code == 0
    ref_dir = tmp_path / "ref"
    ref_dir.mkdir()
    expected_l, expected_r = lib_files(ref_dir, 9, 250, datetime(2026, 6, 10), 7,
                                       per_mille, timeout, retry)
    assert out.read_bytes() == expected_l
    assert rev.read_bytes() == expected_r
    assert stdout == f"lote: 250 -> {out}\nreversos: {expected_r.count(b'\n')} -> {rev}\n"


def test_semilla_de_reversos_es_la_del_lote(tmp_path, capsys):
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    run(["lote", "--semilla", "5", "--cantidad", "200", "--inicio", "2026-03-01",
         "--salida", str(out), "--reversos-salida", str(rev), "--reversos-por-mil", "400",
         "--timeout-por-mil", "300"], capsys)
    records = generate_batch(5, 200, datetime(2026, 3, 1), 7)
    other = generate_reversals(records, 6, 400, 300, 0)
    export_reversals_jsonl(tmp_path / "otra.jsonl", other, schema_version=3)
    same = generate_reversals(records, 5, 400, 300, 0)
    export_reversals_jsonl(tmp_path / "misma.jsonl", same, schema_version=3)
    assert rev.read_bytes() == (tmp_path / "misma.jsonl").read_bytes()
    assert rev.read_bytes() != (tmp_path / "otra.jsonl").read_bytes()


def test_reversos_por_mil_cero_da_archivo_vacio(tmp_path, capsys):
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    code, stdout, stderr = run(BASE + ["--salida", str(out), "--reversos-salida", str(rev),
                                       "--reversos-por-mil", "0"], capsys)
    assert (code, stderr) == (0, "")
    assert rev.read_bytes() == b""
    assert stdout == f"lote: 400 -> {out}\nreversos: 0 -> {rev}\n"


def test_reversos_por_mil_1000(tmp_path, capsys):
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    code, _, _ = run(BASE + ["--salida", str(out), "--reversos-salida", str(rev),
                             "--reversos-por-mil", "1000"], capsys)
    assert code == 0
    _, expected_r = lib_files(tmp_path, 42, 400, datetime(2026, 3, 1), 7, 1000, 0, 0)
    assert rev.read_bytes() == expected_r


def test_ruta_tal_cual_en_stdout(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sub").mkdir()
    code, stdout, _ = run(["lote", "--semilla", "1", "--cantidad", "10", "--inicio", "2026-03-01",
                           "--salida", "./lote.jsonl", "--reversos-salida", "sub/../rev.jsonl",
                           "--reversos-por-mil", "500"], capsys)
    assert code == 0
    lines = stdout.splitlines()
    assert lines[0] == "lote: 10 -> ./lote.jsonl"
    assert lines[1].startswith("reversos: ") and lines[1].endswith(" -> sub/../rev.jsonl")
    assert (tmp_path / "lote.jsonl").exists() and (tmp_path / "rev.jsonl").exists()


def test_sobrescribir_con_los_dos_existentes(tmp_path, capsys):
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    out.write_bytes(b"viejo")
    rev.write_bytes(b"viejo")
    args = BASE + ["--salida", str(out), "--reversos-salida", str(rev), "--reversos-por-mil", "100"]
    code, _, _ = run(args + ["--sobrescribir"], capsys)
    assert code == 0
    expected_l, expected_r = lib_files(tmp_path, 42, 400, datetime(2026, 3, 1), 7, 100, 0, 0)
    assert out.read_bytes() == expected_l
    assert rev.read_bytes() == expected_r


def test_sobrescribir_solo_el_lote_existente(tmp_path, capsys):
    out = tmp_path / "l.jsonl"
    out.write_bytes(b"viejo")
    code, _, _ = run(BASE + ["--salida", str(out), "--sobrescribir"], capsys)
    assert code == 0 and out.read_bytes() != b"viejo"


# ---------- fila 1: argparse ----------


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["--semilla", "1"],
        ["lote", "--cantidad", "5", "--inicio", "2026-03-01", "--salida", "x"],
        ["lote", "--semilla", "1", "--inicio", "2026-03-01", "--salida", "x"],
        ["lote", "--semilla", "1", "--cantidad", "5", "--salida", "x"],
        ["lote", "--semilla", "1", "--cantidad", "5", "--inicio", "2026-03-01"],
        ["lote", "--semilla", "uno", "--cantidad", "5", "--inicio", "2026-03-01", "--salida", "x"],
        ["lote", "--semilla", "1", "--cantidad", "5.5", "--inicio", "2026-03-01", "--salida", "x"],
        ["lote", "--semilla", "1", "--cantidad", "5", "--inicio", "2026-03-01", "--salida", "x",
         "--dias", "x"],
        ["lote", "--semilla", "1", "--cantidad", "5", "--inicio", "2026-03-01", "--salida", "x",
         "--reversos-salida", "y", "--reversos-por-mil", "a"],
    ],
)
def test_fila1_argparse(tmp_path, capsys, monkeypatch, argv):
    monkeypatch.chdir(tmp_path)
    code, stdout, stderr = run(argv, capsys)
    assert code == 2 and stdout == "" and stderr != ""
    assert tree(tmp_path) == []


@pytest.mark.parametrize("fecha", ["2026-1-05", "2026-02-30", "2026-13-01", "20260301",
                                   "2026-03-01 ", "2026/03/01", "26-03-01", "2026-03-011",
                                   "٢٠٢٦-٠٣-٠١", "", "2026-03-01T00:00:00"])
def test_fila1_inicio_estricto(tmp_path, capsys, fecha):
    out = tmp_path / "l.jsonl"
    code, stdout, stderr = run(["lote", "--semilla", "1", "--cantidad", "5", "--inicio", fecha,
                                "--salida", str(out)], capsys)
    assert code == 2 and stdout == "" and stderr != ""
    assert tree(tmp_path) == []


def test_inicio_valido_es_medianoche(tmp_path, capsys):
    out = tmp_path / "l.jsonl"
    code, _, _ = run(["lote", "--semilla", "1", "--cantidad", "20", "--inicio", "2028-02-29",
                      "--salida", str(out)], capsys)
    assert code == 0
    export_batch_jsonl(tmp_path / "ref.jsonl", generate_batch(1, 20, datetime(2028, 2, 29), 7))
    assert out.read_bytes() == (tmp_path / "ref.jsonl").read_bytes()


# ---------- fila 2: coherencia ----------


@pytest.mark.parametrize(
    "extra",
    [
        ["--reversos-salida", "REV"],
        ["--reversos-por-mil", "10"],
        ["--timeout-por-mil", "10"],
        ["--reintento-por-mil", "10"],
        ["--timeout-por-mil", "10", "--reintento-por-mil", "20"],
        ["--reversos-salida", "REV", "--timeout-por-mil", "10"],
        ["--reversos-por-mil", "10", "--reintento-por-mil", "10"],
    ],
)
def test_fila2_coherencia(tmp_path, capsys, extra):
    out = tmp_path / "l.jsonl"
    extra = [str(tmp_path / "r.jsonl") if item == "REV" else item for item in extra]
    code, stdout, stderr = run(BASE + ["--salida", str(out)] + extra, capsys)
    assert code == 2 and stdout == "" and stderr.startswith("error: ")
    assert tree(tmp_path) == []


def test_fila2_timeout_cero_explicito_sin_reversos_tambien_es_error(tmp_path, capsys):
    out = tmp_path / "l.jsonl"
    code, _, stderr = run(BASE + ["--salida", str(out), "--timeout-por-mil", "0"], capsys)
    assert code == 2 and stderr.startswith("error: ") and tree(tmp_path) == []


# ---------- fila 3: mismo destino ----------


def test_fila3_mismo_destino_literal(tmp_path, capsys):
    out = tmp_path / "l.jsonl"
    code, stdout, stderr = run(BASE + ["--salida", str(out), "--reversos-salida", str(out),
                                       "--reversos-por-mil", "10"], capsys)
    assert code == 2 and stdout == "" and stderr.startswith("error: ")
    assert tree(tmp_path) == []


def test_fila3_mismo_destino_relativa_y_absoluta(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    code, stdout, stderr = run(BASE + ["--salida", "x.jsonl", "--reversos-salida",
                                       str(tmp_path / "x.jsonl"), "--reversos-por-mil", "10"],
                               capsys)
    assert code == 2 and stdout == "" and stderr.startswith("error: ")
    assert tree(tmp_path) == []


def test_fila3_mismo_destino_con_punto_punto(tmp_path, capsys, monkeypatch):
    (tmp_path / "sub").mkdir()
    monkeypatch.chdir(tmp_path)
    code, stdout, stderr = run(BASE + ["--salida", "x.jsonl", "--reversos-salida",
                                       "sub/../x.jsonl", "--reversos-por-mil", "10"], capsys)
    assert code == 2 and stdout == "" and stderr.startswith("error: ")
    assert tree(tmp_path) == ["sub"]


def test_fila3_destinos_distintos_no_es_error(tmp_path, capsys, monkeypatch):
    (tmp_path / "sub").mkdir()
    monkeypatch.chdir(tmp_path)
    code, _, _ = run(BASE + ["--salida", "x.jsonl", "--reversos-salida", "sub/x.jsonl",
                             "--reversos-por-mil", "10"], capsys)
    assert code == 0


# ---------- fila 4: InvalidParameterError ----------


@pytest.mark.parametrize(
    "cambio",
    [
        ["--cantidad", "0"],
        ["--cantidad", "-3"],
        ["--dias", "32"],
        ["--dias", "0"],
        ["--reversos-por-mil", "1001"],
        ["--reversos-por-mil", "-1"],
        ["--timeout-por-mil", "1001"],
        ["--reintento-por-mil", "1001"],
        ["--timeout-por-mil", "-1"],
    ],
)
def test_fila4_parametros_invalidos(tmp_path, capsys, cambio):
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    argv = ["lote", "--semilla", "42", "--cantidad", "400", "--inicio", "2026-03-01",
            "--salida", str(out), "--reversos-salida", str(rev), "--reversos-por-mil", "50",
            "--timeout-por-mil", "20", "--reintento-por-mil", "30"]
    if cambio[0] in argv:
        argv[argv.index(cambio[0]) + 1] = cambio[1]
    else:
        argv += cambio
    code, stdout, stderr = run(argv, capsys)
    assert code == 2 and stdout == "" and stderr.startswith("error: ")
    assert tree(tmp_path) == []


def test_fila4_dias_sin_reversos(tmp_path, capsys):
    out = tmp_path / "l.jsonl"
    code, stdout, stderr = run(BASE + ["--salida", str(out), "--dias", "32"], capsys)
    assert code == 2 and stdout == "" and stderr.startswith("error: ") and tree(tmp_path) == []


# ---------- fila 5: BatchError ----------


def test_fila5_batcherror_del_lote(tmp_path, capsys, monkeypatch):
    def fallo(*_args, **_kwargs):
        raise BatchError(1, 10, 0)

    monkeypatch.setattr(cli, "generate_batch", fallo)
    out = tmp_path / "l.jsonl"
    code, stdout, stderr = run(BASE + ["--salida", str(out)], capsys)
    assert code == 4 and stdout == "" and stderr.startswith("error: ")
    assert tree(tmp_path) == []


def test_fila5_batcherror_de_reversos(tmp_path, capsys, monkeypatch):
    def fallo(*_args, **_kwargs):
        raise BatchError(1, 10, 0)

    monkeypatch.setattr(cli, "generate_reversals", fallo)
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    code, stdout, stderr = run(BASE + ["--salida", str(out), "--reversos-salida", str(rev),
                                       "--reversos-por-mil", "50"], capsys)
    assert code == 4 and stdout == "" and stderr.startswith("error: ")
    assert tree(tmp_path) == []


# ---------- fila 6: destinos ----------


def test_fila6_padre_inexistente_del_lote(tmp_path, capsys):
    code, stdout, stderr = run(BASE + ["--salida", str(tmp_path / "no" / "l.jsonl")], capsys)
    assert code == 3 and stdout == "" and stderr.startswith("error: ")
    assert tree(tmp_path) == []


def test_fila6_lote_existente_sin_sobrescribir(tmp_path, capsys):
    out = tmp_path / "l.jsonl"
    out.write_bytes(b"viejo")
    code, stdout, stderr = run(BASE + ["--salida", str(out)], capsys)
    assert code == 3 and stdout == "" and stderr.startswith("error: ")
    assert out.read_bytes() == b"viejo" and tree(tmp_path) == ["l.jsonl"]


def test_fila6_lote_es_directorio(tmp_path, capsys):
    out = tmp_path / "d"
    out.mkdir()
    code, stdout, stderr = run(BASE + ["--salida", str(out), "--sobrescribir"], capsys)
    assert code == 3 and stdout == "" and stderr.startswith("error: ")
    assert tree(tmp_path) == ["d"] and tree(out) == []


def test_fila6_reversos_padre_inexistente_no_escribe_el_lote(tmp_path, capsys):
    out = tmp_path / "l.jsonl"
    code, stdout, stderr = run(BASE + ["--salida", str(out), "--reversos-salida",
                                       str(tmp_path / "no" / "r.jsonl"),
                                       "--reversos-por-mil", "50"], capsys)
    assert code == 3 and stdout == "" and stderr.startswith("error: ")
    assert tree(tmp_path) == []


def test_fila6_reversos_existente_sin_sobrescribir_no_escribe_el_lote(tmp_path, capsys):
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    rev.write_bytes(b"viejo")
    code, stdout, stderr = run(BASE + ["--salida", str(out), "--reversos-salida", str(rev),
                                       "--reversos-por-mil", "50"], capsys)
    assert code == 3 and stdout == "" and stderr.startswith("error: ")
    assert tree(tmp_path) == ["r.jsonl"] and rev.read_bytes() == b"viejo"


def test_fila6_reversos_directorio_con_sobrescribir_no_escribe_el_lote(tmp_path, capsys):
    out, rev = tmp_path / "l.jsonl", tmp_path / "d"
    rev.mkdir()
    code, stdout, stderr = run(BASE + ["--salida", str(out), "--reversos-salida", str(rev),
                                       "--reversos-por-mil", "50", "--sobrescribir"], capsys)
    assert code == 3 and stdout == "" and stderr.startswith("error: ")
    assert tree(tmp_path) == ["d"]


def test_fila6_lote_malo_y_reversos_bueno_no_escribe_reversos(tmp_path, capsys):
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    out.write_bytes(b"viejo")
    code, _, stderr = run(BASE + ["--salida", str(out), "--reversos-salida", str(rev),
                                  "--reversos-por-mil", "50"], capsys)
    assert code == 3 and stderr.startswith("error: ")
    assert tree(tmp_path) == ["l.jsonl"]


# ---------- fila 7: error de escritura ----------


def test_fila7_oserror_en_el_renombrado(tmp_path, capsys, monkeypatch):
    def fallo(*_args, **_kwargs):
        raise OSError("fallo simulado")

    monkeypatch.setattr(os, "replace", fallo)
    out = tmp_path / "l.jsonl"
    code, stdout, stderr = run(BASE + ["--salida", str(out)], capsys)
    assert code == 3 and stdout == "" and stderr.startswith("error: ")
    assert tree(tmp_path) == []


def test_fila7_oserror_en_reversos_con_lote_ya_escrito(tmp_path, capsys, monkeypatch):
    """Hipótesis 5: solo se comprueba el código 3 y que stderr lleve el error."""
    real = os.replace
    llamadas = []

    def fallo_segunda(origen, destino):
        llamadas.append(destino)
        if len(llamadas) == 2:
            raise OSError("fallo simulado")
        return real(origen, destino)

    monkeypatch.setattr(os, "replace", fallo_segunda)
    out, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    code, _, stderr = run(BASE + ["--salida", str(out), "--reversos-salida", str(rev),
                                  "--reversos-por-mil", "50"], capsys)
    assert code == 3 and stderr.startswith("error: ")
    assert not rev.exists() and not (tmp_path / "r.jsonl.part").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignora los permisos")
def test_fila7_directorio_sin_permiso(tmp_path, capsys):
    d = tmp_path / "ro"
    d.mkdir()
    d.chmod(0o500)
    try:
        code, stdout, stderr = run(BASE + ["--salida", str(d / "l.jsonl")], capsys)
    finally:
        d.chmod(0o700)
    assert code == 3 and stdout == "" and stderr.startswith("error: ")
    assert tree(d) == []


# ---------- orden de validación ----------


def test_orden_uso_gana_sobre_destino(tmp_path, capsys):
    """Fila 2 (código 2) y fila 6 (código 3) a la vez: gana la 2."""
    code, stdout, stderr = run(BASE + ["--salida", str(tmp_path / "no" / "l.jsonl"),
                                       "--timeout-por-mil", "10"], capsys)
    assert code == 2 and stdout == "" and stderr.startswith("error: ")


def test_orden_mismo_destino_gana_sobre_destino_existente(tmp_path, capsys):
    out = tmp_path / "l.jsonl"
    out.write_bytes(b"viejo")
    code, _, _ = run(BASE + ["--salida", str(out), "--reversos-salida", str(out),
                             "--reversos-por-mil", "10"], capsys)
    assert code == 2


def test_orden_parametros_ganan_sobre_destino(tmp_path, capsys):
    code, _, stderr = run(["lote", "--semilla", "1", "--cantidad", "0", "--inicio", "2026-03-01",
                           "--salida", str(tmp_path / "no" / "l.jsonl")], capsys)
    assert code == 2 and stderr.startswith("error: ")


def test_orden_batcherror_gana_sobre_destino(tmp_path, capsys, monkeypatch):
    def fallo(*_args, **_kwargs):
        raise BatchError(1, 10, 0)

    monkeypatch.setattr(cli, "generate_batch", fallo)
    code, _, _ = run(BASE + ["--salida", str(tmp_path / "no" / "l.jsonl")], capsys)
    assert code == 4


def test_orden_argparse_gana_sobre_coherencia(tmp_path, capsys):
    code, _, _ = run(["lote", "--semilla", "x", "--cantidad", "5", "--inicio", "2026-03-01",
                      "--salida", str(tmp_path / "l"), "--timeout-por-mil", "10"], capsys)
    assert code == 2


# ---------- dos formas de invocar ----------


def _subprocess(args, cwd):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-m", "iso8583sim.app.cli", *args], cwd=cwd,
                          capture_output=True, text=True, env=env, check=False)


def test_subproceso_exito(tmp_path):
    result = _subprocess(BASE + ["--salida", "l.jsonl", "--reversos-salida", "r.jsonl",
                                 "--reversos-por-mil", "50", "--timeout-por-mil", "20",
                                 "--reintento-por-mil", "300"], tmp_path)
    assert result.returncode == 0 and result.stderr == ""
    ref = tmp_path / "ref"
    ref.mkdir()
    expected_l, expected_r = lib_files(ref, 42, 400, datetime(2026, 3, 1), 7, 50, 20, 300)
    assert (tmp_path / "l.jsonl").read_bytes() == expected_l
    assert (tmp_path / "r.jsonl").read_bytes() == expected_r
    assert result.stdout == (
        f"lote: 400 -> l.jsonl\nreversos: {expected_r.count(b'\n')} -> r.jsonl\n"
    )


def test_subproceso_errores(tmp_path):
    uso = _subprocess(["lote"], tmp_path)
    assert uso.returncode == 2 and uso.stdout == "" and uso.stderr != ""
    destino = _subprocess(BASE + ["--salida", "no/l.jsonl"], tmp_path)
    assert destino.returncode == 3 and destino.stdout == ""
    assert destino.stderr.startswith("error: ")
    coherencia = _subprocess(BASE + ["--salida", "l.jsonl", "--timeout-por-mil", "1"], tmp_path)
    assert coherencia.returncode == 2 and coherencia.stderr.startswith("error: ")
    assert tree(tmp_path) == []


def test_ayuda_sale_con_cero(capsys):
    with pytest.raises(SystemExit) as info:
        cli.main(["--help"])
    assert info.value.code == 0
    assert "lote" in capsys.readouterr().out


def test_main_sin_argv_lee_sys_argv(tmp_path, capsys, monkeypatch):
    out = tmp_path / "l.jsonl"
    monkeypatch.setattr(sys, "argv", ["iso8583sim", *BASE, "--salida", str(out)])
    assert cli.main() == 0
    assert out.exists()
    assert capsys.readouterr().out == f"lote: 400 -> {out}\n"


def test_pyproject_declara_el_script():
    root = Path(__file__).resolve().parents[2]
    texto = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert "[project.scripts]\niso8583sim = \"iso8583sim.app.cli:main\"\n" in texto
