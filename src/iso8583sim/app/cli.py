"""Línea de comandos ``iso8583sim``: genera un lote determinista y lo exporta a JSON Lines.

Solo hay un subcomando, ``lote``. No reimplementa nada: delega en la generación y la
exportación de la biblioteca. Los reversos se exportan siempre con el esquema 3. Con
``--fraude-por-mil`` y ``--rafaga-por-mil`` el lote lleva fraude etiquetado (``inject_fraud``). Con
``--autorizar`` el lote lo decide el autorizador por reglas (``generate_authorized_batch``), después
del fraude, y los reversos salen de ese lote.

Códigos de salida: 0 éxito; 2 error de uso o de parámetros; 3 destino no utilizable o error
de escritura; 4 el lote no hace la ida y vuelta por el códec; 5 error propio no previsto, incluidos
los errores del autorizador (una sola línea en stderr); 1 error interno (un bug): una línea en stderr y la traza completa
en un archivo de log (directorio de ``ISO8583SIM_LOG_DIR`` o ``<temporal>/iso8583sim``).
"""

import argparse
import os
import re
import stat
import sys
import tempfile
import traceback
from datetime import datetime
from pathlib import Path

from iso8583sim.domain.batch import BatchRecord
from iso8583sim.domain.reversals import ReversalRecord
from iso8583sim.shared import Iso8583SimError
from iso8583sim.usecases.batch import BatchError, generate_batch
from iso8583sim.usecases.batch_authorization import generate_authorized_batch
from iso8583sim.domain.fraud import FraudRates
from iso8583sim.usecases.fraud import inject_fraud
from iso8583sim.usecases.export import export_batch_jsonl
from iso8583sim.usecases.export_reversals import export_reversals_jsonl
from iso8583sim.usecases.reversals import generate_reversals
from iso8583sim.features.export import ExportError, path_mode
from iso8583sim.features.generation import InvalidParameterError

EXIT_OK = 0
EXIT_INTERNAL = 1
EXIT_USAGE = 2
EXIT_DESTINATION = 3
EXIT_BATCH = 4
EXIT_UNEXPECTED = 5
LOG_DIR_ENV = "ISO8583SIM_LOG_DIR"

_DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class _LoteExit(Iso8583SimError):
    """Salida anticipada de ``lote``: un paso la lanza con su código y ``_run_lote`` la captura."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def _parse_date(text: str) -> datetime:
    """Convierte ``AAAA-MM-DD`` estricto (10 caracteres, dígitos ASCII, fecha real) a medianoche."""
    if len(text) != 10 or _DATE_PATTERN.fullmatch(text) is None:
        raise argparse.ArgumentTypeError(f"fecha no válida (se espera AAAA-MM-DD): {text!r}")
    try:
        return datetime(int(text[0:4]), int(text[5:7]), int(text[8:10]))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"fecha no válida: {text!r}") from exc


def _build_parser() -> argparse.ArgumentParser:
    """Arma el analizador de argumentos con el subcomando ``lote``."""
    parser = argparse.ArgumentParser(prog="iso8583sim", description="Simulador ISO 8583")
    subparsers = parser.add_subparsers(dest="comando", required=True, metavar="comando")
    lote = subparsers.add_parser("lote", help="genera un lote (y sus reversos) y lo exporta")
    lote.add_argument("--semilla", type=int, required=True)
    lote.add_argument("--cantidad", type=int, required=True)
    lote.add_argument("--inicio", type=_parse_date, required=True, metavar="AAAA-MM-DD")
    lote.add_argument("--dias", type=int, default=7)
    lote.add_argument("--salida", required=True)
    lote.add_argument("--reversos-salida", default=None)
    lote.add_argument("--reversos-por-mil", type=int, default=None)
    lote.add_argument("--timeout-por-mil", type=int, default=None)
    lote.add_argument("--reintento-por-mil", type=int, default=None)
    lote.add_argument("--fraude-por-mil", type=int, default=None)
    lote.add_argument("--rafaga-por-mil", type=int, default=None)
    lote.add_argument("--sobrescribir", action="store_true")
    lote.add_argument("--autorizar", action="store_true")
    return parser


def _fail(code: int, message: str) -> int:
    """Escribe ``error: <mensaje>`` en stderr y devuelve el código."""
    print(f"error: {message}", file=sys.stderr)
    return code


def _usage_error(args: argparse.Namespace) -> str | None:
    """Fila 2: coherencia entre las opciones de reversos; devuelve el mensaje o ``None``."""
    if (args.reversos_salida is None) != (args.reversos_por_mil is None):
        return "--reversos-salida y --reversos-por-mil van juntas"
    if args.reversos_salida is None:
        if args.timeout_por_mil is not None:
            return "--timeout-por-mil requiere --reversos-salida"
        if args.reintento_por_mil is not None:
            return "--reintento-por-mil requiere --reversos-salida"
    return None


def _destination_error(path: str, overwrite: bool) -> str | None:
    """Fila 6: ``None`` si el destino es utilizable; si no, el motivo. No crea nada."""
    if path == "":
        return "el destino no puede estar vacío"
    if "\x00" in path:
        return f"el destino contiene el carácter NUL: {path!r}"
    destination = Path(path)
    try:
        parent_mode = path_mode(destination.parent)
        if parent_mode is None or not stat.S_ISDIR(parent_mode):
            return f"el directorio padre no existe: {path}"
        mode = path_mode(destination)
        if mode is not None and (not overwrite or not stat.S_ISREG(mode)):
            return f"el destino ya existe y no se puede sobrescribir: {path}"
    except OSError as exc:
        return f"el destino no es utilizable: {path!r}: {exc}"
    return None


def _same_destination(first: str, second: str) -> bool:
    """``True`` si ambas rutas se resuelven al mismo destino; si no se pueden resolver, ``False``."""
    try:
        return Path(first).resolve() == Path(second).resolve()
    except (OSError, ValueError):
        return False


def _argument_error(args: argparse.Namespace) -> str | None:
    """Filas 2 y 3, en ese orden: coherencia de opciones y destinos distintos."""
    message = _usage_error(args)
    if message is not None:
        return message
    if args.reversos_salida is not None and _same_destination(args.salida, args.reversos_salida):
        return "--salida y --reversos-salida son el mismo destino"
    return None


def _fraud_rates(args: argparse.Namespace) -> FraudRates | None:
    """Tasas de fraude de las opciones: ``None`` si no se dio ninguna; la que falta vale 0."""
    if args.fraude_por_mil is None and args.rafaga_por_mil is None:
        return None
    return FraudRates(args.fraude_por_mil or 0, args.rafaga_por_mil or 0)


def _generate(args: argparse.Namespace) -> tuple[tuple[BatchRecord, ...], tuple[ReversalRecord, ...]]:
    """Filas 4 y 5: genera el lote (autorizado o no) y, si se piden, sus reversos."""
    rates = _fraud_rates(args)
    try:
        if args.autorizar:
            records = generate_authorized_batch(
                args.semilla, args.cantidad, args.inicio, args.dias, rates
            )
        else:
            records = generate_batch(args.semilla, args.cantidad, args.inicio, args.dias)
            if rates is not None:
                records = inject_fraud(records, args.semilla, rates)
        reversals: tuple[ReversalRecord, ...] = ()
        if args.reversos_salida is not None:
            reversals = generate_reversals(
                records,
                args.semilla,
                args.reversos_por_mil,
                args.timeout_por_mil or 0,
                args.reintento_por_mil or 0,
            )
    except InvalidParameterError as exc:
        raise _LoteExit(EXIT_USAGE, str(exc)) from exc
    except BatchError as exc:
        raise _LoteExit(EXIT_BATCH, str(exc)) from exc
    return records, reversals


def _first_destination_error(args: argparse.Namespace) -> str | None:
    """Fila 6: el primer destino no utilizable (lote y luego reversos) o ``None``."""
    destinations = [args.salida]
    if args.reversos_salida is not None:
        destinations.append(args.reversos_salida)
    for destination in destinations:
        message = _destination_error(destination, args.sobrescribir)
        if message is not None:
            return message
    return None


def _export(
    args: argparse.Namespace,
    records: tuple[BatchRecord, ...],
    reversals: tuple[ReversalRecord, ...],
) -> list[str]:
    """Fila 7: escribe los archivos y devuelve las líneas de salida (sin imprimirlas)."""
    try:
        written = export_batch_jsonl(args.salida, records, args.sobrescribir)
        lines = [f"lote: {written} -> {args.salida}"]
        if args.reversos_salida is not None:
            written = export_reversals_jsonl(
                args.reversos_salida, reversals, args.sobrescribir, schema_version=3
            )
            lines.append(f"reversos: {written} -> {args.reversos_salida}")
    except ExportError as exc:
        raise _LoteExit(EXIT_DESTINATION, str(exc)) from exc
    return lines


def _raise_if_message(code: int, message: str | None) -> None:
    """Lanza ``_LoteExit(code, message)`` si hay mensaje (``is not None``: el vacío también falla)."""
    if message is not None:
        raise _LoteExit(code, message)


def _run_lote(args: argparse.Namespace) -> int:
    """Ejecuta ``lote`` en el orden de validación del contrato (el primero que falla gana)."""
    try:
        _raise_if_message(EXIT_USAGE, _argument_error(args))
        records, reversals = _generate(args)
        _raise_if_message(EXIT_DESTINATION, _first_destination_error(args))
        lines = _export(args, records, reversals)
    except _LoteExit as exit_:
        return _fail(exit_.code, str(exit_))
    for line in lines:
        print(line)
    return EXIT_OK


def _write_log(text: str) -> str | None:
    """Escribe ``text`` en un archivo nuevo del directorio de logs; devuelve su ruta o ``None``."""
    configured = os.environ.get(LOG_DIR_ENV)
    log_dir = Path(configured) if configured else Path(tempfile.gettempdir()) / "iso8583sim"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(prefix="error-", suffix=".log", dir=log_dir)
        with os.fdopen(descriptor, "w", encoding="utf-8", errors="backslashreplace") as handle:
            handle.write(text)
    except OSError:
        return None
    return name


def _internal_error(exc: Exception) -> int:
    """Error interno: traza al log y una línea en stderr (si no hay log, la traza va a stderr)."""
    text = "".join(traceback.format_exception(exc))
    detail = " ".join(str(exc).splitlines()).encode("utf-8", "backslashreplace").decode("utf-8")
    summary = f"error: interno (no previsto): {type(exc).__name__}: {detail}"
    log_path = _write_log(text)
    if log_path is None:
        print(text, end="" if text.endswith("\n") else "\n", file=sys.stderr)
        print(f"{summary}; no se pudo escribir el log", file=sys.stderr)
    else:
        print(f"{summary}; detalle en {log_path}", file=sys.stderr)
    return EXIT_INTERNAL


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada: devuelve el código de salida (argparse puede lanzar ``SystemExit``)."""
    args = _build_parser().parse_args(argv)
    try:
        return _run_lote(args)
    except Iso8583SimError as exc:
        return _fail(EXIT_UNEXPECTED, str(exc))
    except Exception as exc:
        return _internal_error(exc)


if __name__ == "__main__":
    sys.exit(main())
