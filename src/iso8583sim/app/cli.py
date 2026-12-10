"""Línea de comandos ``iso8583sim lote``: genera un lote determinista y lo exporta a JSONL.

Solo compone funciones de la biblioteca (``generate_batch``, ``generate_reversals`` y las dos
exportaciones); no reimplementa ni transforma nada. Los reversos se exportan siempre con el
esquema 3.

Códigos de salida: 0 éxito; 2 error de uso o de parámetros; 3 destino no utilizable o error de
escritura; 4 el lote no hace la ida y vuelta por el códec.
"""

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

from iso8583sim.app.batch import BatchError, generate_batch
from iso8583sim.app.export import export_batch_jsonl
from iso8583sim.app.export_reversals import export_reversals_jsonl
from iso8583sim.app.reversals import generate_reversals
from iso8583sim.features.export import ExportError
from iso8583sim.features.generation import InvalidParameterError

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_DESTINATION = 3
EXIT_CODEC = 4

_DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _parse_date(text: str) -> datetime:
    """Convierte ``AAAA-MM-DD`` estricto (dígitos ASCII, fecha real) en ``datetime`` a las 00:00:00."""
    if not _DATE_PATTERN.fullmatch(text):
        raise argparse.ArgumentTypeError(f"fecha inválida {text!r}: se espera AAAA-MM-DD")
    try:
        return datetime(int(text[0:4]), int(text[5:7]), int(text[8:10]))
    except ValueError:
        raise argparse.ArgumentTypeError(f"fecha inválida {text!r}: no existe en el calendario")


def _build_parser() -> argparse.ArgumentParser:
    """Arma el analizador de argumentos con el subcomando obligatorio ``lote``."""
    parser = argparse.ArgumentParser(prog="iso8583sim", allow_abbrev=False)
    subparsers = parser.add_subparsers(dest="comando", required=True)
    lote = subparsers.add_parser(
        "lote", help="genera un lote (y sus reversos) y lo exporta a JSON Lines", allow_abbrev=False
    )
    lote.add_argument("--semilla", type=int, required=True)
    lote.add_argument("--cantidad", type=int, required=True)
    lote.add_argument("--inicio", type=_parse_date, required=True, help="AAAA-MM-DD")
    lote.add_argument("--dias", type=int, default=7)
    lote.add_argument("--salida", required=True)
    lote.add_argument("--reversos-salida", default=None)
    lote.add_argument("--reversos-por-mil", type=int, default=None)
    lote.add_argument("--timeout-por-mil", type=int, default=None)
    lote.add_argument("--reintento-por-mil", type=int, default=None)
    lote.add_argument("--sobrescribir", action="store_true")
    return parser


def _fail(code: int, message: str) -> int:
    """Escribe ``error: <mensaje>`` en stderr y devuelve el código."""
    print(f"error: {message}", file=sys.stderr)
    return code


def _usage_error(args: argparse.Namespace) -> str | None:
    """Filas 2 y 3 de la tabla: coherencia de opciones y mismo destino. ``None`` si todo bien."""
    has_path = args.reversos_salida is not None
    has_rate = args.reversos_por_mil is not None
    if has_path != has_rate:
        return "--reversos-salida y --reversos-por-mil deben ir juntas"
    if not has_path and (args.timeout_por_mil is not None or args.reintento_por_mil is not None):
        return "--timeout-por-mil y --reintento-por-mil requieren --reversos-salida"
    if has_path and Path(args.salida).resolve() == Path(args.reversos_salida).resolve():
        return "--salida y --reversos-salida son el mismo destino"
    return None


def _destination_error(path: str, overwrite: bool) -> str | None:
    """Fila 6: comprueba que el destino sea utilizable sin crear nada. ``None`` si lo es."""
    destination = Path(path)
    if not destination.parent.is_dir():
        return f"el directorio padre de {path} no existe"
    if destination.exists():
        if not overwrite:
            return f"{path} ya existe (use --sobrescribir)"
        if not destination.is_file():
            return f"{path} existe y no es un archivo regular"
    return None


def _run_lote(args: argparse.Namespace) -> int:
    """Ejecuta ``lote`` en el orden del contrato; el primer error gana."""
    message = _usage_error(args)
    if message is not None:
        return _fail(EXIT_USAGE, message)

    with_reversals = args.reversos_salida is not None
    try:
        records = generate_batch(args.semilla, args.cantidad, args.inicio, args.dias)
        reversals = None
        if with_reversals:
            reversals = generate_reversals(
                records,
                args.semilla,
                args.reversos_por_mil,
                args.timeout_por_mil or 0,
                args.reintento_por_mil or 0,
            )
    except InvalidParameterError as exc:
        return _fail(EXIT_USAGE, str(exc))
    except BatchError as exc:
        return _fail(EXIT_CODEC, str(exc))

    paths = [args.salida] + ([args.reversos_salida] if with_reversals else [])
    for path in paths:
        message = _destination_error(path, args.sobrescribir)
        if message is not None:
            return _fail(EXIT_DESTINATION, message)

    try:
        batch_lines = export_batch_jsonl(args.salida, records, args.sobrescribir)
        reversal_lines = None
        if reversals is not None:
            reversal_lines = export_reversals_jsonl(
                args.reversos_salida, reversals, args.sobrescribir, schema_version=3
            )
    except ExportError as exc:
        return _fail(EXIT_DESTINATION, str(exc))

    print(f"lote: {batch_lines} -> {args.salida}")
    if reversal_lines is not None:
        print(f"reversos: {reversal_lines} -> {args.reversos_salida}")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada: devuelve el código de salida (argparse puede salir con ``SystemExit``)."""
    args = _build_parser().parse_args(sys.argv[1:] if argv is None else argv)
    return _run_lote(args)


if __name__ == "__main__":
    sys.exit(main())
