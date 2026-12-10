"""Pruebas de la CLI ``iso8583sim lote`` (spec 017): contrato, códigos, orden y bytes."""

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from iso8583sim.app import cli
from iso8583sim.app.batch import BatchError, generate_batch
from iso8583sim.app.export import export_batch_jsonl
from iso8583sim.app.export_reversals import export_reversals_jsonl
from iso8583sim.app.reversals import generate_reversals

START = datetime(2026, 3, 1)


def run(argv, capsys):
    """Ejecuta main(argv); devuelve (código, stdout, stderr). SystemExit se traduce a su código."""
    try:
        code = cli.main([str(a) for a in argv])
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def base(tmp_path, **extra):
    """Argumentos mínimos con salida en tmp_path."""
    return ["lote", "--semilla", 42, "--cantidad", 50, "--inicio", "2026-03-01",
            "--salida", tmp_path / "l.jsonl"] + list(extra.get("more", []))


def rev_args(tmp_path, por_mil=50, timeout=20, reintento=300):
    return [
        "--reversos-salida", tmp_path / "r.jsonl", "--reversos-por-mil", por_mil,
        "--timeout-por-mil", timeout, "--reintento-por-mil", reintento,
    ]


def no_files(tmp_path):
    return sorted(p.name for p in tmp_path.iterdir())


# ---------- éxito y bytes ----------

def test_lote_solo_bytes_y_stdout(tmp_path, capsys):
    out = tmp_path / "l.jsonl"
    code, stdout, stderr = run(
        ["lote", "--semilla", 7, "--cantidad", 30, "--inicio", "2026-03-01", "--salida", out],
        capsys,
    )
    assert (code, stderr) == (0, "")
    assert stdout == f"lote: 30 -> {out}\n"
    ref = tmp_path / "ref.jsonl"
    export_batch_jsonl(ref, generate_batch(7, 30, START))
    assert out.read_bytes() == ref.read_bytes()
    assert no_files(tmp_path) == ["l.jsonl", "ref.jsonl"]


def test_lote_con_reversos_reintentos_y_sin_respuesta(tmp_path, capsys):
    lote, rev = tmp_path / "l.jsonl", tmp_path / "r.jsonl"
    code, stdout, stderr = run(
        ["lote", "--semilla", 42, "--cantidad", 400, "--inicio", "2026-03-01", "--salida", lote,
         "--reversos-salida", rev, "--reversos-por-mil", 50, "--timeout-por-mil", 20,
         "--reintento-por-mil", 300],
        capsys,
    )
    records = generate_batch(42, 400, START)
    reversals = generate_reversals(records, 42, 50, 20, 300)
    expected_lote, expected_rev = tmp_path / "e1.jsonl", tmp_path / "e2.jsonl"
    n = export_batch_jsonl(expected_lote, records)
    m = export_reversals_jsonl(expected_rev, reversals, schema_version=3)
    assert (code, stderr) == (0, "")
    assert stdout == f"lote: {n} -> {lote}\nreversos: {m} -> {rev}\n"
    assert n == 400 and m != n
    assert lote.read_bytes() == expected_lote.read_bytes()
    assert rev.read_bytes() == expected_rev.read_bytes()
    assert b'"schema_version":3' in rev.read_bytes()


def test_magnitudes_distintas_no_se_cruzan(tmp_path, capsys):
    # por mil 200/100/500: un cruce entre las tres magnitudes cambiaría los bytes
    argv = base(tmp_path) + rev_args(tmp_path, 200, 100, 500)
    argv[argv.index("--cantidad") + 1] = 300
    code, _, _ = run(argv, capsys)
    assert code == 0
    records = generate_batch(42, 300, START)
    good = tmp_path / "good.jsonl"
    export_reversals_jsonl(good, generate_reversals(records, 42, 200, 100, 500), schema_version=3)
    assert (tmp_path / "r.jsonl").read_bytes() == good.read_bytes()
    for wrong in [(100, 200, 500), (500, 100, 200), (200, 500, 100)]:
        bad = tmp_path / "bad.jsonl"
        bad.unlink(missing_ok=True)
        export_reversals_jsonl(bad, generate_reversals(records, 42, *wrong), schema_version=3)
        assert bad.read_bytes() != good.read_bytes()


def test_semilla_de_reversos_es_la_del_lote(tmp_path, capsys):
    argv = ["lote", "--semilla", 5, "--cantidad", 200, "--inicio", "2026-03-01",
            "--salida", tmp_path / "l.jsonl"] + rev_args(tmp_path, 300, 100, 200)
    assert run(argv, capsys)[0] == 0
    records = generate_batch(5, 200, START)
    ok, other = tmp_path / "ok.jsonl", tmp_path / "otro.jsonl"
    export_reversals_jsonl(ok, generate_reversals(records, 5, 300, 100, 200), schema_version=3)
    export_reversals_jsonl(other, generate_reversals(records, 6, 300, 100, 200), schema_version=3)
    assert ok.read_bytes() != other.read_bytes()
    assert (tmp_path / "r.jsonl").read_bytes() == ok.read_bytes()


def test_dias_se_pasa_y_por_defecto_es_7(tmp_path, capsys):
    a, b, c = tmp_path / "a.jsonl", tmp_path / "b.jsonl", tmp_path / "c.jsonl"
    common = ["lote", "--semilla", 3, "--cantidad", 60, "--inicio", "2026-03-01"]
    assert run(common + ["--salida", a], capsys)[0] == 0
    assert run(common + ["--salida", b, "--dias", 7], capsys)[0] == 0
    assert run(common + ["--salida", c, "--dias", 2], capsys)[0] == 0
    assert a.read_bytes() == b.read_bytes()
    ref = tmp_path / "ref.jsonl"
    export_batch_jsonl(ref, generate_batch(3, 60, START, 2))
    assert c.read_bytes() == ref.read_bytes() != a.read_bytes()


def test_inicio_pasa_a_las_00_00_00(tmp_path, capsys):
    out = tmp_path / "l.jsonl"
    assert run(["lote", "--semilla", 1, "--cantidad", 10, "--inicio", "2026-05-17",
                "--salida", out], capsys)[0] == 0
    ref = tmp_path / "ref.jsonl"
    export_batch_jsonl(ref, generate_batch(1, 10, datetime(2026, 5, 17)))
    assert out.read_bytes() == ref.read_bytes()


def test_por_mil_cero_escribe_reversos_vacio(tmp_path, capsys):
    code, stdout, _ = run(base(tmp_path) + ["--reversos-salida", tmp_path / "r.jsonl",
                                            "--reversos-por-mil", 0], capsys)
    assert code == 0
    assert (tmp_path / "r.jsonl").read_bytes() == b""
    assert stdout.splitlines()[1] == f"reversos: 0 -> {tmp_path / 'r.jsonl'}"


def test_por_mil_1000(tmp_path, capsys):
    code, _, _ = run(base(tmp_path) + ["--reversos-salida", tmp_path / "r.jsonl",
                                       "--reversos-por-mil", 1000], capsys)
    assert code == 0
    ref = tmp_path / "ref.jsonl"
    export_reversals_jsonl(ref, generate_reversals(generate_batch(42, 50, START), 42, 1000),
                           schema_version=3)
    assert (tmp_path / "r.jsonl").read_bytes() == ref.read_bytes()


def test_timeout_y_reintento_por_defecto_son_cero(tmp_path, capsys):
    code, _, _ = run(base(tmp_path) + ["--reversos-salida", tmp_path / "r.jsonl",
                                       "--reversos-por-mil", 400], capsys)
    assert code == 0
    ref = tmp_path / "ref.jsonl"
    export_reversals_jsonl(ref, generate_reversals(generate_batch(42, 50, START), 42, 400, 0, 0),
                           schema_version=3)
    assert (tmp_path / "r.jsonl").read_bytes() == ref.read_bytes()


def test_solo_timeout_con_reversos(tmp_path, capsys):
    code, _, _ = run(base(tmp_path) + ["--reversos-salida", tmp_path / "r.jsonl",
                                       "--reversos-por-mil", 100, "--timeout-por-mil", 400],
                     capsys)
    assert code == 0
    ref = tmp_path / "ref.jsonl"
    export_reversals_jsonl(ref, generate_reversals(generate_batch(42, 50, START), 42, 100, 400, 0),
                           schema_version=3)
    assert (tmp_path / "r.jsonl").read_bytes() == ref.read_bytes()


def test_solo_reintento_con_reversos(tmp_path, capsys):
    argv = ["lote", "--semilla", 42, "--cantidad", 300, "--inicio", "2026-03-01",
            "--salida", tmp_path / "l.jsonl", "--reversos-salida", tmp_path / "r.jsonl",
            "--reversos-por-mil", 100, "--timeout-por-mil", 400, "--reintento-por-mil", 900]
    assert run(argv, capsys)[0] == 0
    ref = tmp_path / "ref.jsonl"
    export_reversals_jsonl(
        ref, generate_reversals(generate_batch(42, 300, START), 42, 100, 400, 900), schema_version=3
    )
    assert (tmp_path / "r.jsonl").read_bytes() == ref.read_bytes()


def test_ruta_tal_cual_en_stdout(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sub").mkdir()
    code, stdout, stderr = run(
        ["lote", "--semilla", 1, "--cantidad", 5, "--inicio", "2026-03-01",
         "--salida", "./lote.jsonl", "--reversos-salida", "sub/../rev.jsonl",
         "--reversos-por-mil", 1000], capsys)
    assert code == 0 and stderr == ""
    lines = stdout.splitlines()
    assert lines[0] == "lote: 5 -> ./lote.jsonl"
    assert lines[1].startswith("reversos: ") and lines[1].endswith(" -> sub/../rev.jsonl")
    assert (tmp_path / "lote.jsonl").exists() and (tmp_path / "rev.jsonl").exists()


def test_sobrescribir_con_dos_archivos_existentes(tmp_path, capsys):
    argv = base(tmp_path) + rev_args(tmp_path)
    (tmp_path / "l.jsonl").write_text("viejo")
    (tmp_path / "r.jsonl").write_text("viejo")
    code, stdout, _ = run(argv + ["--sobrescribir"], capsys)
    assert code == 0 and stdout.count("\n") == 2
    assert (tmp_path / "l.jsonl").read_bytes() != b"viejo"
    assert (tmp_path / "r.jsonl").read_bytes() != b"viejo"
    assert not list(tmp_path.glob("*.part"))


def test_sobrescribir_solo_lote_existente(tmp_path, capsys):
    (tmp_path / "l.jsonl").write_text("viejo")
    assert run(base(tmp_path) + ["--sobrescribir"], capsys)[0] == 0
    assert (tmp_path / "l.jsonl").read_bytes() != b"viejo"


# ---------- fila 1: argparse ----------

@pytest.mark.parametrize("quitar", ["--semilla", "--cantidad", "--inicio", "--salida"])
def test_fila1_falta_opcion_obligatoria(tmp_path, capsys, quitar):
    argv = base(tmp_path)
    i = argv.index(quitar)
    del argv[i:i + 2]
    code, out, err = run(argv, capsys)
    assert (code, out) == (2, "") and err
    assert no_files(tmp_path) == []


def test_fila1_sin_subcomando(capsys):
    code, out, err = run([], capsys)
    assert (code, out) == (2, "") and err


@pytest.mark.parametrize("opcion,valor", [
    ("--semilla", "x"), ("--cantidad", "1.5"), ("--dias", "abc"),
])
def test_fila1_entero_invalido(tmp_path, capsys, opcion, valor):
    argv = base(tmp_path)
    if opcion in argv:
        argv[argv.index(opcion) + 1] = valor
    else:
        argv += [opcion, valor]
    code, out, err = run(argv, capsys)
    assert (code, out) == (2, "") and err
    assert no_files(tmp_path) == []


@pytest.mark.parametrize("opcion", ["--reversos-por-mil", "--timeout-por-mil", "--reintento-por-mil"])
def test_fila1_entero_invalido_en_por_mil(tmp_path, capsys, opcion):
    argv = base(tmp_path) + ["--reversos-salida", tmp_path / "r.jsonl", "--reversos-por-mil", 10]
    if opcion == "--reversos-por-mil":
        argv[-1] = "diez"
    else:
        argv += [opcion, "diez"]
    code, out, err = run(argv, capsys)
    assert (code, out) == (2, "") and err
    assert no_files(tmp_path) == []


@pytest.mark.parametrize("fecha", [
    "2026-1-05", "2026-02-30", "2026-13-01", "20260301", "2026/03/01", "2026-03-01 ",
    " 2026-03-01", "2026-03-01\n", "2026-03-01T00:00:00", "", "0000-01-01",
    "٢٠٢٦-03-01", "26-03-01", "2026-03-1",
])
def test_fila1_inicio_estricto(tmp_path, capsys, fecha):
    argv = base(tmp_path)
    argv[argv.index("--inicio") + 1] = fecha
    code, out, err = run(argv, capsys)
    assert (code, out) == (2, "") and err
    assert no_files(tmp_path) == []


def test_inicio_bisiesto_valido(tmp_path, capsys):
    argv = base(tmp_path)
    argv[argv.index("--inicio") + 1] = "2028-02-29"
    assert run(argv, capsys)[0] == 0


# ---------- fila 2: coherencia ----------

def test_fila2_reversos_salida_sin_por_mil(tmp_path, capsys):
    code, out, err = run(base(tmp_path) + ["--reversos-salida", tmp_path / "r.jsonl"], capsys)
    assert (code, out) == (2, "") and err.startswith("error: ")
    assert no_files(tmp_path) == []


def test_fila2_por_mil_sin_reversos_salida(tmp_path, capsys):
    code, out, err = run(base(tmp_path) + ["--reversos-por-mil", 10], capsys)
    assert (code, out) == (2, "") and err.startswith("error: ")
    assert no_files(tmp_path) == []


def test_fila2_timeout_solo(tmp_path, capsys):
    code, out, err = run(base(tmp_path) + ["--timeout-por-mil", 10], capsys)
    assert (code, out) == (2, "") and err.startswith("error: ")
    assert no_files(tmp_path) == []


def test_fila2_reintento_solo(tmp_path, capsys):
    code, out, err = run(base(tmp_path) + ["--reintento-por-mil", 10], capsys)
    assert (code, out) == (2, "") and err.startswith("error: ")
    assert no_files(tmp_path) == []


def test_fila2_timeout_con_cero_explicito_sigue_siendo_error(tmp_path, capsys):
    code, out, err = run(base(tmp_path) + ["--timeout-por-mil", 0], capsys)
    assert (code, out) == (2, "") and err.startswith("error: ")


def test_fila2_reintento_con_cero_explicito_sigue_siendo_error(tmp_path, capsys):
    code, out, err = run(base(tmp_path) + ["--reintento-por-mil", 0], capsys)
    assert (code, out) == (2, "") and err.startswith("error: ")


# ---------- fila 3: mismo destino ----------

def test_fila3_misma_ruta_literal(tmp_path, capsys):
    p = tmp_path / "x.jsonl"
    argv = base(tmp_path)
    argv[argv.index("--salida") + 1] = str(p)
    code, out, err = run(argv + ["--reversos-salida", p, "--reversos-por-mil", 10], capsys)
    assert (code, out) == (2, "") and err.startswith("error: ")
    assert no_files(tmp_path) == []


def test_fila3_con_punto_y_absoluta(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    argv = ["lote", "--semilla", 1, "--cantidad", 5, "--inicio", "2026-03-01",
            "--salida", "x.jsonl", "--reversos-salida", tmp_path / "x.jsonl",
            "--reversos-por-mil", 10]
    code, out, err = run(argv, capsys)
    assert (code, out) == (2, "") and err.startswith("error: ")
    assert no_files(tmp_path) == []


def test_fila3_con_punto_punto(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sub").mkdir()
    argv = ["lote", "--semilla", 1, "--cantidad", 5, "--inicio", "2026-03-01",
            "--salida", "x.jsonl", "--reversos-salida", "sub/../x.jsonl",
            "--reversos-por-mil", 10]
    code, out, err = run(argv, capsys)
    assert (code, out) == (2, "") and err.startswith("error: ")
    assert no_files(tmp_path) == ["sub"]


def test_fila3_rutas_distintas_no_son_mismo_destino(tmp_path, capsys):
    argv = ["lote", "--semilla", 1, "--cantidad", 5, "--inicio", "2026-03-01",
            "--salida", tmp_path / "x.jsonl", "--reversos-salida", tmp_path / "y.jsonl",
            "--reversos-por-mil", 10]
    assert run(argv, capsys)[0] == 0


# ---------- fila 4: parámetros ----------

@pytest.mark.parametrize("opcion,valor", [
    ("--cantidad", 0), ("--cantidad", -1), ("--dias", 0), ("--dias", 32),
])
def test_fila4_parametros_del_lote(tmp_path, capsys, opcion, valor):
    argv = base(tmp_path)
    if opcion in argv:
        argv[argv.index(opcion) + 1] = valor
    else:
        argv += [opcion, valor]
    code, out, err = run(argv, capsys)
    assert (code, out) == (2, "") and err.startswith("error: ")
    assert no_files(tmp_path) == []


@pytest.mark.parametrize("por_mil,timeout,reintento", [
    (1001, 0, 0), (-1, 0, 0), (10, 1001, 0), (10, -1, 0), (10, 0, 1001), (10, 0, -1),
])
def test_fila4_por_mil_fuera_de_rango(tmp_path, capsys, por_mil, timeout, reintento):
    argv = base(tmp_path) + rev_args(tmp_path, por_mil, timeout, reintento)
    code, out, err = run(argv, capsys)
    assert (code, out) == (2, "") and err.startswith("error: ")
    assert no_files(tmp_path) == []


def test_fila4_por_mil_en_limites_validos(tmp_path, capsys):
    argv = base(tmp_path) + rev_args(tmp_path, 1000, 1000, 1000)
    assert run(argv, capsys)[0] == 0


# ---------- fila 5: BatchError ----------

def test_fila5_batch_error_da_4(tmp_path, capsys, monkeypatch):
    def boom(*a, **k):
        raise BatchError(1, 5, 0)
    monkeypatch.setattr(cli, "generate_batch", boom)
    code, out, err = run(base(tmp_path), capsys)
    assert (code, out) == (4, "") and err.startswith("error: ")
    assert no_files(tmp_path) == []


def test_fila5_batch_error_en_reversos_da_4(tmp_path, capsys, monkeypatch):
    def boom(*a, **k):
        raise BatchError(1, 5, 0)
    monkeypatch.setattr(cli, "generate_reversals", boom)
    code, out, err = run(base(tmp_path) + rev_args(tmp_path), capsys)
    assert (code, out) == (4, "") and err.startswith("error: ")
    assert no_files(tmp_path) == []


# ---------- fila 6: destinos ----------

def test_fila6_padre_inexistente_salida(tmp_path, capsys):
    argv = base(tmp_path)
    argv[argv.index("--salida") + 1] = str(tmp_path / "no" / "l.jsonl")
    code, out, err = run(argv, capsys)
    assert (code, out) == (3, "") and err.startswith("error: ")
    assert no_files(tmp_path) == []


def test_fila6_salida_existe_sin_sobrescribir(tmp_path, capsys):
    (tmp_path / "l.jsonl").write_text("viejo")
    code, out, err = run(base(tmp_path), capsys)
    assert (code, out) == (3, "") and err.startswith("error: ")
    assert (tmp_path / "l.jsonl").read_text() == "viejo"


def test_fila6_salida_es_directorio(tmp_path, capsys):
    (tmp_path / "l.jsonl").mkdir()
    code, out, err = run(base(tmp_path) + ["--sobrescribir"], capsys)
    assert (code, out) == (3, "") and err.startswith("error: ")
    assert (tmp_path / "l.jsonl").is_dir()


def test_fila6_segundo_destino_padre_inexistente_no_escribe_el_lote(tmp_path, capsys):
    argv = base(tmp_path) + ["--reversos-salida", tmp_path / "no" / "r.jsonl",
                             "--reversos-por-mil", 10]
    code, out, err = run(argv, capsys)
    assert (code, out) == (3, "") and err.startswith("error: ")
    assert no_files(tmp_path) == []


def test_fila6_segundo_destino_existe_sin_sobrescribir_no_escribe_el_lote(tmp_path, capsys):
    (tmp_path / "r.jsonl").write_text("viejo")
    code, out, err = run(base(tmp_path) + rev_args(tmp_path), capsys)
    assert (code, out) == (3, "") and err.startswith("error: ")
    assert no_files(tmp_path) == ["r.jsonl"]
    assert (tmp_path / "r.jsonl").read_text() == "viejo"


def test_fila6_segundo_destino_directorio_con_sobrescribir_no_escribe_el_lote(tmp_path, capsys):
    (tmp_path / "r.jsonl").mkdir()
    code, out, err = run(base(tmp_path) + rev_args(tmp_path) + ["--sobrescribir"], capsys)
    assert (code, out) == (3, "") and err.startswith("error: ")
    assert no_files(tmp_path) == ["r.jsonl"]


def test_fila6_primer_destino_malo_con_segundo_bueno(tmp_path, capsys):
    (tmp_path / "l.jsonl").write_text("viejo")
    code, out, err = run(base(tmp_path) + rev_args(tmp_path), capsys)
    assert (code, out) == (3, "") and err.startswith("error: ")
    assert no_files(tmp_path) == ["l.jsonl"]


def test_fila6_destino_con_ruta_vacia(tmp_path, capsys):
    argv = base(tmp_path)
    argv[argv.index("--salida") + 1] = ""
    code, out, err = run(argv, capsys)
    assert (code, out) == (3, "") and err.startswith("error: ")


# ---------- fila 7: escritura ----------

def test_fila7_oserror_en_replace(tmp_path, capsys, monkeypatch):
    def boom(*a, **k):
        raise OSError("simulado")
    monkeypatch.setattr(os, "replace", boom)
    code, out, err = run(base(tmp_path), capsys)
    assert (code, out) == (3, "") and err.startswith("error: ")
    assert no_files(tmp_path) == []


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="requiere usuario sin privilegios")
def test_fila7_directorio_sin_permiso_de_escritura(tmp_path, capsys):
    d = tmp_path / "ro"
    d.mkdir()
    d.chmod(0o500)
    try:
        argv = base(tmp_path)
        argv[argv.index("--salida") + 1] = str(d / "l.jsonl")
        code, out, err = run(argv, capsys)
    finally:
        d.chmod(0o700)
    assert (code, out) == (3, "") and err.startswith("error: ")
    assert list(d.iterdir()) == []


# ---------- orden ----------

def test_orden_uso_gana_sobre_destino(tmp_path, capsys):
    # fila 2 (código 2) y fila 6 (código 3) a la vez: gana el 2 y no se toca nada
    (tmp_path / "l.jsonl").write_text("viejo")
    code, out, err = run(base(tmp_path) + ["--timeout-por-mil", 5], capsys)
    assert (code, out) == (2, "") and err.startswith("error: ")
    assert (tmp_path / "l.jsonl").read_text() == "viejo"


def test_orden_parametros_gana_sobre_destino(tmp_path, capsys):
    # fila 4 (2) y fila 6 (3): cantidad 0 con destino ya existente
    (tmp_path / "l.jsonl").write_text("viejo")
    argv = base(tmp_path)
    argv[argv.index("--cantidad") + 1] = "0"
    code, out, err = run(argv, capsys)
    assert (code, out) == (2, "") and err.startswith("error: ")


def test_orden_por_mil_invalido_gana_sobre_destino_de_reversos(tmp_path, capsys):
    argv = base(tmp_path) + ["--reversos-salida", tmp_path / "no" / "r.jsonl",
                             "--reversos-por-mil", 2000]
    code, out, err = run(argv, capsys)
    assert (code, out) == (2, "") and err.startswith("error: ")


def test_orden_mismo_destino_gana_sobre_parametros(tmp_path, capsys):
    # ambos son 2; verifica que no se genera nada ni se escribe
    p = tmp_path / "x.jsonl"
    argv = ["lote", "--semilla", 1, "--cantidad", 0, "--inicio", "2026-03-01", "--salida", p,
            "--reversos-salida", p, "--reversos-por-mil", 10]
    code, out, err = run(argv, capsys)
    assert (code, out) == (2, "") and err.startswith("error: ")
    assert no_files(tmp_path) == []


def test_orden_batch_error_gana_sobre_destino(tmp_path, capsys, monkeypatch):
    def boom(*a, **k):
        raise BatchError(1, 5, 0)
    monkeypatch.setattr(cli, "generate_batch", boom)
    (tmp_path / "l.jsonl").write_text("viejo")
    code, out, err = run(base(tmp_path), capsys)
    assert (code, out) == (4, "")


# ---------- las dos formas de invocar ----------

def _subprocess(argv, cwd):
    return subprocess.run(
        [sys.executable, "-m", "iso8583sim.app.cli", *[str(a) for a in argv]],
        capture_output=True, text=True, cwd=cwd, check=False,
    )


def test_subproceso_exito(tmp_path):
    argv = ["lote", "--semilla", 42, "--cantidad", 100, "--inicio", "2026-03-01",
            "--salida", "l.jsonl", "--reversos-salida", "r.jsonl", "--reversos-por-mil", 50,
            "--timeout-por-mil", 20, "--reintento-por-mil", 300]
    result = _subprocess(argv, tmp_path)
    assert result.returncode == 0 and result.stderr == ""
    records = generate_batch(42, 100, START)
    reversals = generate_reversals(records, 42, 50, 20, 300)
    exp = tmp_path / "exp"
    exp.mkdir()
    n = export_batch_jsonl(exp / "l.jsonl", records)
    m = export_reversals_jsonl(exp / "r.jsonl", reversals, schema_version=3)
    assert result.stdout == f"lote: {n} -> l.jsonl\nreversos: {m} -> r.jsonl\n"
    assert (tmp_path / "l.jsonl").read_bytes() == (exp / "l.jsonl").read_bytes()
    assert (tmp_path / "r.jsonl").read_bytes() == (exp / "r.jsonl").read_bytes()


@pytest.mark.parametrize("argv,code", [
    (["lote", "--semilla", 1], 2),
    (["lote", "--semilla", 1, "--cantidad", 0, "--inicio", "2026-03-01", "--salida", "l.jsonl"], 2),
    (["lote", "--semilla", 1, "--cantidad", 3, "--inicio", "2026-03-01",
      "--salida", "no/l.jsonl"], 3),
])
def test_subproceso_errores(tmp_path, argv, code):
    result = _subprocess(argv, tmp_path)
    assert result.returncode == code
    assert result.stdout == "" and result.stderr
    assert list(tmp_path.iterdir()) == []


def test_ayuda_sale_con_0(capsys):
    code, out, _ = run(["lote", "--help"], capsys)
    assert code == 0 and out
